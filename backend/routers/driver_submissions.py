"""
FleetGuard — Driver Approval-Queue Submission Router

Strictly locked to DRIVER accounts. Inserts PENDING rows into `copilot_approval_queue`
without writing directly to authoritative domain tables (`fuel_transactions`,
`expenses`, or `operational_events`).
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Header, HTTPException, Request, UploadFile, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy import select

from database import bind_session_tenant, get_uow
from infrastructure.llm.provider import LLMProviderError, LLMServiceUnavailableError, LLMValidationError
from infrastructure.uow import AbstractUnitOfWork
from models.approval_queue import CopilotApprovalQueueItem
from models.document import Document, DocumentStorageStatus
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
from services.file_upload_service import (
    MIME_TO_EXT,
    read_bounded_file,
    storage_service,
    validate_and_sanitize_image,
)
from services.receipt_extraction_service import (
    ALLOWED_RECEIPT_MIMES,
    MAX_RECEIPT_BYTES,
    ReceiptExtractionService,
    extract_odometer_km,
)
from services.fuel_audit_service import audit_fuel_receipt
from services.watchtower_service import WatchtowerService
from services.whatsapp_service import dispatch_approval_alert_background
from config import settings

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


def _parse_captured_at(raw_dt: Optional[str]) -> Optional[datetime]:
    if not raw_dt or not str(raw_dt).strip():
        return None
    try:
        dt = datetime.fromisoformat(str(raw_dt).strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


@router.post("/receipt", status_code=status.HTTP_201_CREATED)
async def submit_driver_receipt(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    gps_lat: Optional[float] = Form(None),
    gps_lng: Optional[float] = Form(None),
    odometer_image: Optional[UploadFile] = File(None),
    odometer_km_manual: Optional[int] = Form(None),
    captured_lat: Optional[float] = Form(None),
    captured_lng: Optional[float] = Form(None),
    captured_at: Optional[str] = Form(None),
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

    # Process optional live dashboard odometer image & OCR (never blocks receipt submission)
    odometer_image_url: Optional[str] = None
    odometer_image_sha256: Optional[str] = None
    odometer_ocr_raw: Optional[str] = None
    odometer_ocr_status = "NOT_PROVIDED"
    ocr_odometer_km: Optional[int] = None

    if odometer_image is not None:
        try:
            odo_raw_bytes = await read_bounded_file(odometer_image, MAX_RECEIPT_BYTES)
        except Exception:
            odo_raw_bytes = b""

        if odo_raw_bytes:
            odometer_image_sha256 = hashlib.sha256(odo_raw_bytes).hexdigest()
            try:
                sanitized_odo, odo_mime = validate_and_sanitize_image(odo_raw_bytes)
                if odo_mime in ALLOWED_RECEIPT_MIMES:
                    odo_path = await storage_service.upload_bytes(
                        data=sanitized_odo,
                        folder="odometers",
                        content_type=odo_mime,
                        company_id=driver.company_id,
                    )
                    odo_ext = MIME_TO_EXT.get(odo_mime, ".jpg")
                    odo_doc = Document(
                        id=uuid.uuid4(),
                        company_id=driver.company_id,
                        original_filename=(
                            os.path.basename((odometer_image.filename or "").strip())
                            or f"odometer{odo_ext}"
                        )[:255],
                        mime_type=odo_mime,
                        storage_path=odo_path,
                        status=DocumentStorageStatus.STORED,
                        category="Fuel Odometer",
                        uploaded_by=f"user_{current_user.id}",
                        document_metadata={
                            "odometer_image_sha256": odometer_image_sha256,
                            "source": "driver_submission_odometer",
                        },
                    )
                    session.add(odo_doc)
                    await session.flush()
                    odometer_image_url = await storage_service.create_preview_signed_url_async(
                        odo_path,
                        expected_company_id=driver.company_id,
                    )
                    odo_ocr = await extract_odometer_km(sanitized_odo)
                    ocr_odometer_km = odo_ocr.odometer_km
                    odometer_ocr_raw = odo_ocr.raw_text
                    odometer_ocr_status = odo_ocr.status
                else:
                    odometer_ocr_status = "UNREADABLE"
            except Exception:
                odometer_ocr_status = "UNREADABLE"

    manual_odo_clean = (
        int(odometer_km_manual)
        if odometer_km_manual is not None and int(odometer_km_manual) >= 0
        else None
    )
    resolved_odometer_km = (
        ocr_odometer_km
        if ocr_odometer_km is not None
        else (manual_odo_clean if manual_odo_clean is not None else draft.odometer_km)
    )

    eff_cap_lat = captured_lat if captured_lat is not None else gps_lat
    eff_cap_lng = captured_lng if captured_lng is not None else gps_lng
    parsed_captured_at = _parse_captured_at(captured_at)
    if parsed_captured_at is None and (eff_cap_lat is not None or eff_cap_lng is not None or odometer_image is not None):
        parsed_captured_at = datetime.now(timezone.utc)

    gps_match = await evaluate_gps_match(session, driver.company_id, vehicle_id, eff_cap_lat, eff_cap_lng)
    resolved_vehicle_id = draft.matched_vehicle_id or vehicle_id

    draft_payload = draft.model_dump(mode="json")
    draft_payload["gps_match"] = gps_match
    draft_payload["odometer_km"] = resolved_odometer_km
    draft_payload["odometer_km_manual"] = manual_odo_clean
    draft_payload["odometer_ocr_status"] = odometer_ocr_status
    draft_payload["odometer_ocr_raw"] = odometer_ocr_raw
    draft_payload["odometer_image_url"] = odometer_image_url
    draft_payload["odometer_image_sha256"] = odometer_image_sha256
    draft_payload["captured_lat"] = eff_cap_lat
    draft_payload["captured_lng"] = eff_cap_lng
    draft_payload["captured_at"] = (
        parsed_captured_at.isoformat() if parsed_captured_at is not None else None
    )

    audit_result = await audit_fuel_receipt(
        session,
        driver.company_id,
        draft_payload,
        resolved_vehicle_id,
        trip_id,
    )

    draft_payload["audit_flags"] = list(audit_result.flags)
    draft_payload["rupee_impact_inr"] = audit_result.rupee_impact_inr
    draft_payload["explanation"] = audit_result.explanation
    draft_payload["audit_metadata"] = audit_result.audit_metadata

    item = CopilotApprovalQueueItem(
        id=uuid.uuid4(),
        company_id=driver.company_id,
        submission_type="FUEL_RECEIPT",
        status="PENDING",
        driver_id=driver.id,
        vehicle_id=resolved_vehicle_id,
        trip_id=trip_id,
        source_channel="DRIVER_APP_CAMERA",
        draft_payload=draft_payload,
        attachment_document_id=draft.receipt_document_id,
        attachment_sha256=draft.receipt_sha256,
        bill_number=(draft.bill_number.strip().upper() if draft.bill_number else None),
        audit_flags=list(audit_result.flags),
        rupee_impact_inr=audit_result.rupee_impact_inr,
        explanation=audit_result.explanation[:500] if audit_result.explanation else None,
        audit_metadata=audit_result.audit_metadata,
        gps_lat=eff_cap_lat,
        gps_lng=eff_cap_lng,
        odometer_km=resolved_odometer_km,
        odometer_image_url=odometer_image_url,
        odometer_image_sha256=odometer_image_sha256,
        odometer_ocr_raw=odometer_ocr_raw[:255] if odometer_ocr_raw else None,
        captured_lat=eff_cap_lat,
        captured_lng=eff_cap_lng,
        captured_at=parsed_captured_at,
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
    # Gate WhatsApp alert: only ping owners on real audited cash leaks
    if settings.WHATSAPP_ENABLED and audit_result.is_flagged:
        background_tasks.add_task(
            dispatch_approval_alert_background,
            company_id=driver.company_id,
            approval_id=str(item.id),
            card_type="FUEL_LEAK",
            vehicle_id=item.vehicle_id,
            driver_id=item.driver_id,
            draft_payload=dict(item.draft_payload or {}),
        )
    return JSONResponse(status_code=status.HTTP_201_CREATED, content=jsonable_encoder(out))


@router.post("/pod", status_code=status.HTTP_201_CREATED)
async def submit_driver_pod(
    background_tasks: BackgroundTasks,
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
    if settings.WHATSAPP_ENABLED:
        background_tasks.add_task(
            dispatch_approval_alert_background,
            company_id=driver.company_id,
            approval_id=str(item.id),
            card_type="SETTLEMENT_READY",
            vehicle_id=item.vehicle_id,
            driver_id=item.driver_id,
            draft_payload=dict(item.draft_payload or {}),
        )
    return JSONResponse(status_code=status.HTTP_201_CREATED, content=jsonable_encoder(out))


@router.post("/incident", status_code=status.HTTP_201_CREATED)
async def submit_driver_incident(
    background_tasks: BackgroundTasks,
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
    if settings.WHATSAPP_ENABLED:
        haystack = f"{clean_title} {clean_desc}".lower()
        inferred_type = (
            "FUEL_LEAK"
            if any(k in haystack for k in ("fuel", "diesel", "leak", "bill"))
            else "GPS_DROPOUT"
        )
        background_tasks.add_task(
            dispatch_approval_alert_background,
            company_id=driver.company_id,
            approval_id=str(item.id),
            card_type=inferred_type,
            vehicle_id=item.vehicle_id,
            driver_id=item.driver_id,
            draft_payload=dict(item.draft_payload or {}),
        )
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
