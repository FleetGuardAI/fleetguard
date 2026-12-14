"""
FleetGuard — Driver Approval-Queue Submission Router

Strictly locked to DRIVER accounts. Inserts PENDING rows into `copilot_approval_queue`
without writing directly to authoritative domain tables (`fuel_transactions`,
`expenses`, or `operational_events`).
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, UploadFile, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy import select

from database import bind_session_tenant, get_uow
from infrastructure.llm.provider import LLMProviderError, LLMServiceUnavailableError, LLMValidationError
from infrastructure.uow import AbstractUnitOfWork
from models.approval_queue import CopilotApprovalQueueItem
from models.driver_domain import Driver, DriverStatus
from models.user import User, UserRole
from routers.ws_driver import emit_ws_room_event
from schemas.approval_queue import ApprovalQueueListResponse
from services.approval_queue_service import (
    evaluate_gps_match,
    resolve_driver_assignment,
    stage_submission_image,
    to_approval_item_out,
)
from services.auth_service import get_current_user
from services.receipt_extraction_service import ReceiptExtractionService
from services.watchtower_service import WatchtowerService

router = APIRouter(
    prefix="/api/v1/driver/submissions",
    tags=["Driver Submissions"],
)


def _get_session(uow: AbstractUnitOfWork):
    return getattr(uow, "session", None) or getattr(uow, "_session", None)


async def _require_driver_uow_context(
    current_user: User = Depends(get_current_user),
    uow: AbstractUnitOfWork = Depends(get_uow),
) -> tuple[User, Driver, AbstractUnitOfWork]:
    if current_user.role != UserRole.DRIVER and getattr(current_user, "user_type", None) != "DRIVER":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This endpoint is strictly restricted to Driver accounts.",
        )

    session = _get_session(uow)
    await bind_session_tenant(session, current_user.company_id)

    driver = (
        await session.execute(
            select(Driver).where(
                Driver.user_id == current_user.id,
                Driver.company_id == current_user.company_id,
            )
        )
    ).scalar_one_or_none()
    if driver is None or driver.status != DriverStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Authenticated user is not an active driver.",
        )
    return current_user, driver, uow


async def _find_existing_by_idempotency(
    session: Any,
    company_id: int,
    idempotency_key: Optional[str],
) -> tuple[str, Optional[CopilotApprovalQueueItem]]:
    key = (idempotency_key or "").strip()
    if not key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key header is required.",
        )
    if len(key) > 64:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key exceeds maximum length of 64 characters.",
        )

    existing = (
        await session.execute(
            select(CopilotApprovalQueueItem).where(
                CopilotApprovalQueueItem.company_id == company_id,
                CopilotApprovalQueueItem.idempotency_key == key,
            )
        )
    ).scalar_one_or_none()
    return key, existing


@router.post("/receipt", status_code=status.HTTP_201_CREATED)
async def submit_driver_receipt(
    file: UploadFile = File(...),
    gps_lat: Optional[float] = Form(None),
    gps_lng: Optional[float] = Form(None),
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    ctx: tuple[User, Driver, AbstractUnitOfWork] = Depends(_require_driver_uow_context),
):
    current_user, driver, uow = ctx
    session = _get_session(uow)
    idem_key, existing = await _find_existing_by_idempotency(session, driver.company_id, idempotency_key)
    if existing is not None:
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(to_approval_item_out(existing)),
        )

    vehicle_id, trip_id = await resolve_driver_assignment(session, driver.company_id, driver.id)
    try:
        draft = await ReceiptExtractionService(
            db=uow,
            company_id=driver.company_id,
            user_id=current_user.id,
        ).extract_receipt(
            file=file,
            context_vehicle_id=str(vehicle_id) if vehicle_id is not None else None,
        )
    except HTTPException:
        await uow.rollback()
        raise
    except LLMValidationError as ve:
        await uow.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(ve) or "Could not read receipt image cleanly.",
        )
    except (LLMServiceUnavailableError, LLMProviderError) as se:
        await uow.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(se) or "Receipt Vision service is temporarily unavailable.",
        )
    except Exception:
        await uow.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Could not process the receipt image. Please upload a clear PNG or JPG image.",
        )
    gps_match = await evaluate_gps_match(session, driver.company_id, vehicle_id, gps_lat, gps_lng)

    draft_payload = draft.model_dump(mode="json")
    draft_payload["gps_match"] = gps_match

    item = CopilotApprovalQueueItem(
        id=uuid.uuid4(),
        company_id=driver.company_id,
        submission_type="FUEL_RECEIPT",
        status="PENDING",
        driver_id=driver.id,
        vehicle_id=draft.matched_vehicle_id or vehicle_id,
        trip_id=trip_id,
        source_channel="DRIVER_APP_CAMERA",
        draft_payload=draft_payload,
        attachment_document_id=draft.receipt_document_id,
        attachment_sha256=draft.receipt_sha256,
        gps_lat=gps_lat,
        gps_lng=gps_lng,
        idempotency_key=idem_key,
    )
    session.add(item)
    await session.flush()
    await uow.commit()
    await session.refresh(item)

    out = to_approval_item_out(item)
    await emit_ws_room_event(
        f"company:{driver.company_id}:owners",
        "approval_queue.created",
        out.model_dump(mode="json"),
    )
    try:
        await WatchtowerService(
            db=session,
            company_id=driver.company_id,
            ws_broadcaster=emit_ws_room_event,
        ).evaluate_and_dispatch(rules=["DRIVER_INCIDENT"], vehicle_id=vehicle_id)
    except Exception:
        pass
    return JSONResponse(status_code=status.HTTP_201_CREATED, content=jsonable_encoder(out))


@router.post("/pod", status_code=status.HTTP_201_CREATED)
async def submit_driver_pod(
    file: UploadFile = File(...),
    gps_lat: Optional[float] = Form(None),
    gps_lng: Optional[float] = Form(None),
    remarks: Optional[str] = Form(None),
    receiver_name: Optional[str] = Form(None),
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    ctx: tuple[User, Driver, AbstractUnitOfWork] = Depends(_require_driver_uow_context),
):
    current_user, driver, uow = ctx
    session = _get_session(uow)
    idem_key, existing = await _find_existing_by_idempotency(session, driver.company_id, idempotency_key)
    if existing is not None:
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(to_approval_item_out(existing)),
        )

    vehicle_id, trip_id = await resolve_driver_assignment(session, driver.company_id, driver.id)
    doc, sha256, preview_url = await stage_submission_image(
        session,
        company_id=driver.company_id,
        uploaded_by_user_id=current_user.id,
        file=file,
        category="Proof of Delivery",
    )
    gps_match = await evaluate_gps_match(session, driver.company_id, vehicle_id, gps_lat, gps_lng)

    item = CopilotApprovalQueueItem(
        id=uuid.uuid4(),
        company_id=driver.company_id,
        submission_type="POD_UPLOAD",
        status="PENDING",
        driver_id=driver.id,
        vehicle_id=vehicle_id,
        trip_id=trip_id,
        source_channel="DRIVER_APP_CAMERA",
        draft_payload={
            "trip_id": trip_id,
            "vehicle_id": vehicle_id,
            "remarks": remarks,
            "receiver_name": receiver_name,
            "preview_url": preview_url,
            "gps_match": gps_match,
        },
        attachment_document_id=str(doc.id),
        attachment_sha256=sha256,
        gps_lat=gps_lat,
        gps_lng=gps_lng,
        idempotency_key=idem_key,
    )
    session.add(item)
    await session.flush()
    await uow.commit()
    await session.refresh(item)

    out = to_approval_item_out(item)
    await emit_ws_room_event(
        f"company:{driver.company_id}:owners",
        "approval_queue.created",
        out.model_dump(mode="json"),
    )
    try:
        await WatchtowerService(
            db=session,
            company_id=driver.company_id,
            ws_broadcaster=emit_ws_room_event,
        ).evaluate_and_dispatch(rules=["DRIVER_INCIDENT"], vehicle_id=vehicle_id)
    except Exception:
        pass
    return JSONResponse(status_code=status.HTTP_201_CREATED, content=jsonable_encoder(out))


@router.post("/incident", status_code=status.HTTP_201_CREATED)
async def submit_driver_incident(
    request: Request,
    file: Optional[UploadFile] = File(None),
    title: Optional[str] = Form(None),
    description: Optional[str] = Form(None),
    gps_lat: Optional[float] = Form(None),
    gps_lng: Optional[float] = Form(None),
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    ctx: tuple[User, Driver, AbstractUnitOfWork] = Depends(_require_driver_uow_context),
):
    current_user, driver, uow = ctx
    session = _get_session(uow)
    idem_key, existing = await _find_existing_by_idempotency(session, driver.company_id, idempotency_key)
    if existing is not None:
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(to_approval_item_out(existing)),
        )

    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        try:
            body = json.loads((await request.body()).decode("utf-8") or "{}")
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid JSON incident payload.")
        title = body.get("title")
        description = body.get("description")
        gps_lat = body.get("gps_lat")
        gps_lng = body.get("gps_lng")

    clean_title = (title or "Driver Incident Report").strip()[:160]
    clean_desc = (description or "").strip()[:1000]
    if not clean_desc:
        raise HTTPException(status_code=400, detail="Incident description is required.")

    vehicle_id, trip_id = await resolve_driver_assignment(session, driver.company_id, driver.id)
    doc_id: Optional[str] = None
    sha256: Optional[str] = None
    preview_url: Optional[str] = None
    if file is not None:
        doc, sha256, preview_url = await stage_submission_image(
            session,
            company_id=driver.company_id,
            uploaded_by_user_id=current_user.id,
            file=file,
            category="Incident Report",
        )
        doc_id = str(doc.id)

    gps_match = await evaluate_gps_match(session, driver.company_id, vehicle_id, gps_lat, gps_lng)

    item = CopilotApprovalQueueItem(
        id=uuid.uuid4(),
        company_id=driver.company_id,
        submission_type="INCIDENT_REPORT",
        status="PENDING",
        driver_id=driver.id,
        vehicle_id=vehicle_id,
        trip_id=trip_id,
        source_channel="DRIVER_APP_CAMERA",
        draft_payload={
            "title": clean_title,
            "description": clean_desc,
            "priority": "high",
            "preview_url": preview_url,
            "gps_match": gps_match,
        },
        attachment_document_id=doc_id,
        attachment_sha256=sha256,
        gps_lat=gps_lat,
        gps_lng=gps_lng,
        idempotency_key=idem_key,
    )
    session.add(item)
    await session.flush()
    await uow.commit()
    await session.refresh(item)

    out = to_approval_item_out(item)
    await emit_ws_room_event(
        f"company:{driver.company_id}:owners",
        "approval_queue.created",
        out.model_dump(mode="json"),
    )
    try:
        await WatchtowerService(
            db=session,
            company_id=driver.company_id,
            ws_broadcaster=emit_ws_room_event,
        ).evaluate_and_dispatch(rules=["DRIVER_INCIDENT"], vehicle_id=vehicle_id)
    except Exception:
        pass
    return JSONResponse(status_code=status.HTTP_201_CREATED, content=jsonable_encoder(out))


@router.get("/mine", response_model=ApprovalQueueListResponse)
async def list_my_driver_submissions(
    ctx: tuple[User, Driver, AbstractUnitOfWork] = Depends(_require_driver_uow_context),
) -> ApprovalQueueListResponse:
    _, driver, uow = ctx
    session = _get_session(uow)
    rows = (
        await session.execute(
            select(CopilotApprovalQueueItem)
            .where(
                CopilotApprovalQueueItem.company_id == driver.company_id,
                CopilotApprovalQueueItem.driver_id == driver.id,
            )
            .order_by(CopilotApprovalQueueItem.created_at.desc())
        )
    ).scalars().all()
    items = [to_approval_item_out(r) for r in rows]
    return ApprovalQueueListResponse(items=items, total_count=len(items))
