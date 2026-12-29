"""
FleetGuard — Proof of Delivery Router
"""

import logging
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status, BackgroundTasks
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.proof_of_delivery import ProofOfDelivery
from models.trip_domain import Trip, TripStatus
from routers.driver_mobile import get_current_driver
from models.driver_domain import Driver
from services.trip_completion_service import TripCompletionService

logger = logging.getLogger("fleetguard.pod")

router = APIRouter(prefix="/api/v1/driver-app", tags=["Proof of Delivery"])


class PodCreateRequest(BaseModel):
    signature_url: Optional[str] = None
    photos: List[str] = []
    invoice_url: Optional[str] = None
    remarks: Optional[str] = None
    receiver_name: Optional[str] = None


class PodResponse(BaseModel):
    id: int
    trip_id: int
    driver_id: int
    company_id: int
    signature_url: Optional[str]
    photos: List[str]
    invoice_url: Optional[str]
    remarks: Optional[str]
    receiver_name: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


@router.post("/pod/{trip_id}", response_model=PodResponse, status_code=status.HTTP_201_CREATED)
async def submit_pod(
    trip_id: int,
    payload: PodCreateRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    driver: Driver = Depends(get_current_driver),
):
    """Submit proof of delivery for a trip."""
    stmt = select(Trip).where(
        Trip.id == trip_id, 
        Trip.driver_id == driver.id, 
        Trip.company_id == driver.company_id
    ).with_for_update()
    result = await db.execute(stmt)
    trip = result.scalar_one_or_none()
    if trip is None:
        raise HTTPException(404, "Trip not found")

    if trip.status in (TripStatus.CREATED, TripStatus.CANCELLED):
        raise HTTPException(400, f"Cannot submit POD for trip in status '{trip.status.value}'")

    # Check for existing POD to prevent duplicate rows / repeated side effects
    stmt_pod = select(ProofOfDelivery).where(
        ProofOfDelivery.trip_id == trip.id,
        ProofOfDelivery.company_id == driver.company_id
    ).with_for_update()
    result_pod = await db.execute(stmt_pod)
    pod = result_pod.scalar_one_or_none()

    if pod is not None:
        # Idempotent update on existing POD without re-triggering completion side effects
        if payload.signature_url is not None:
            pod.signature_url = payload.signature_url
        if payload.photos:
            pod.photos = payload.photos
        if payload.invoice_url is not None:
            pod.invoice_url = payload.invoice_url
        if payload.remarks is not None:
            pod.remarks = payload.remarks
        if payload.receiver_name is not None:
            pod.receiver_name = payload.receiver_name

        await db.flush()
        await _link_pod_documents_to_trip(
            db,
            trip=trip,
            driver=driver,
            pod=pod,
            signature_url=payload.signature_url,
            photos=payload.photos,
            invoice_url=payload.invoice_url,
            receiver_name=payload.receiver_name,
        )
        await db.commit()
        await db.refresh(pod)
        return PodResponse.model_validate(pod)

    # First-time POD submission
    pod = ProofOfDelivery(
        trip_id=trip.id,
        driver_id=driver.id,
        company_id=driver.company_id,
        signature_url=payload.signature_url,
        photos=payload.photos,
        invoice_url=payload.invoice_url,
        remarks=payload.remarks,
        receiver_name=payload.receiver_name,
    )
    db.add(pod)

    # Complete the trip if not already completed
    if trip.status != TripStatus.COMPLETED:
        trip.status = TripStatus.COMPLETED
        trip.actual_end_time = datetime.now(timezone.utc)

        from services.trip_service import create_trip_operational_event
        from models.operational_event import EventType
        event = create_trip_operational_event(
            company_id=driver.company_id,
            event_type=EventType.TRIP_COMPLETED,
            trip_business_id=trip.trip_id,
            payload={"trigger": "pod_submission"},
            created_by=f"driver:{driver.id}"
        )
        db.add(event)

        # Trigger canonical telemetry calculation in background
        background_tasks.add_task(
            TripCompletionService.run_telemetry_finalization_task,
            trip.id,
            driver.company_id,
        )

    await db.flush()
    await _link_pod_documents_to_trip(
        db,
        trip=trip,
        driver=driver,
        pod=pod,
        signature_url=payload.signature_url,
        photos=payload.photos,
        invoice_url=payload.invoice_url,
        receiver_name=payload.receiver_name,
    )
    from services.audit_service import record_driver_audit_event
    await record_driver_audit_event(
        db, driver=driver, action="POD_SUBMITTED", category="TRIP_MANAGEMENT",
        resource_type="POD", resource_id=str(pod.id), resource_name=trip.trip_id,
        new_value={"trip_id": trip.id, "receiver_name": payload.receiver_name},
    )
    await db.commit()
    await db.refresh(pod)

    logger.info(f"POD submitted for trip {trip_id}")

    return PodResponse.model_validate(pod)


def _extract_storage_object_path(val: Optional[str], bucket: str) -> Optional[str]:
    """Recover relative object key from either a raw path or a signed Supabase/mock URL."""
    if not val:
        return None
    raw = str(val).strip()
    if "://" not in raw:
        return raw
    base = raw.split("?", 1)[0]
    for marker in (f"/object/sign/{bucket}/", f"/object/public/{bucket}/", "/object/sign/"):
        if marker in base:
            return base.split(marker, 1)[1].lstrip("/")
    return raw


async def _link_pod_documents_to_trip(
    db: AsyncSession,
    *,
    trip: Trip,
    driver: Driver,
    pod: ProofOfDelivery,
    signature_url: Optional[str],
    photos: Optional[list[str]],
    invoice_url: Optional[str],
    receiver_name: Optional[str],
) -> None:
    """Attach uploaded POD signature/photos/invoice documents strictly to the Trip (never Driver)."""
    import uuid
    from models.document import Document, DocumentStorageStatus, DocumentVerificationStatus
    from services.file_upload_service import storage_service
    from services.document_taxonomy import resolve_trip_group

    bucket = storage_service.bucket
    entries: list[tuple[str, str, str, str, str]] = []
    if signature_url:
        p = _extract_storage_object_path(signature_url, bucket)
        if p:
            entries.append((p, "RECEIVER_SIGNATURE", f"Receiver Signature ({receiver_name or 'POD'})", "image/png", "CAPTURED"))
    if invoice_url:
        p = _extract_storage_object_path(invoice_url, bucket)
        if p:
            mime = "application/pdf" if p.lower().endswith(".pdf") else "image/jpeg"
            entries.append((p, "INVOICE", "Delivery Invoice / Challan", mime, "UPLOADED"))
    for idx, photo in enumerate(photos or [], start=1):
        p = _extract_storage_object_path(photo, bucket)
        if p:
            entries.append((p, "DELIVERY_PHOTO", f"Delivery Photo #{idx}", "image/jpeg", "UPLOADED"))

    for obj_path, cat, disp_name, mime, doc_status in entries:
        existing = (
            await db.execute(
                select(Document).where(
                    Document.company_id == driver.company_id,
                    Document.storage_path == obj_path,
                )
            )
        ).scalars().first()
        if existing:
            existing.target_type = "TRIP"
            existing.target_id = str(trip.id)
            existing.trip_id = trip.id
            existing.driver_id = driver.id
            existing.category = cat
            existing.document_group = resolve_trip_group(cat)
            existing.needs_manual_review = False
            existing.is_current = True
            existing.document_status = doc_status
            existing.name = existing.name or disp_name
            db.add(existing)
        elif "://" not in obj_path:
            ext = ".pdf" if mime == "application/pdf" else (".png" if mime == "image/png" else ".jpg")
            doc = Document(
                id=uuid.uuid4(),
                original_filename=f"pod_{pod.id}_{cat.lower()}{ext}",
                mime_type=mime,
                storage_path=obj_path,
                status=DocumentStorageStatus.AVAILABLE,
                verification_status=DocumentVerificationStatus.APPROVED,
                uploaded_by=f"driver_{driver.id}",
                company_id=driver.company_id,
                name=disp_name,
                category=cat,
                is_non_expiring=True,
                non_expiring_justification="POD delivery artifact linked to trip",
                target_id=str(trip.id),
                target_type="TRIP",
                trip_id=trip.id,
                driver_id=driver.id,
                document_group=resolve_trip_group(cat),
                is_current=True,
                is_generated=False,
                needs_manual_review=False,
                document_status=doc_status,
            )
            db.add(doc)



@router.get("/pod/{trip_id}", response_model=PodResponse)
async def get_pod(
    trip_id: int,
    db: AsyncSession = Depends(get_db),
    driver: Driver = Depends(get_current_driver),
):
    """Get POD for a specific trip."""
    result = await db.execute(
        select(ProofOfDelivery).where(
            ProofOfDelivery.trip_id == trip_id,
            ProofOfDelivery.driver_id == driver.id,
            ProofOfDelivery.company_id == driver.company_id
        )
    )
    pod = result.scalar_one_or_none()

    if pod is None:
        raise HTTPException(404, "POD not found for trip")

    from services.file_upload_service import storage_service

    def resolve_url(val: Optional[str]) -> Optional[str]:
        if not val:
            return None
        if not val.startswith("http://") and not val.startswith("https://"):
            return storage_service.create_signed_url(val, expected_company_id=pod.company_id) or val
        return val

    return PodResponse(
        id=pod.id,
        trip_id=pod.trip_id,
        driver_id=pod.driver_id,
        company_id=pod.company_id,
        signature_url=resolve_url(pod.signature_url),
        photos=[resolve_url(p) for p in (pod.photos or []) if p],
        invoice_url=resolve_url(pod.invoice_url),
        remarks=pod.remarks,
        receiver_name=pod.receiver_name,
        created_at=pod.created_at,
    )
