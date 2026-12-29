"""
FleetGuard — Copilot Approval Queue Service

Manages driver submission assignment/GPS verification, owner 1-tap approval/rejection
with row locking, domain event commits, and post-commit WebSocket notifications.
"""

from __future__ import annotations

import hashlib
import math
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.approval_queue import CopilotApprovalQueueItem
from models.document import Document, DocumentStorageStatus
from models.evidence import Evidence, EvidenceStatus, EvidenceType
from models.location_tracking import VehicleCurrentLocation
from models.operational_event import (
    CaptureMethod,
    EntityType,
    EventType,
    VerificationStatus as OESVerificationStatus,
)
from models.proof_of_delivery import ProofOfDelivery
from models.trip_domain import Trip, TripStatus
from models.vehicle_domain import Vehicle
from repositories.operational_event_repository import OperationalEventRepository
from routers.ws_driver import emit_ws_room_event
from schemas.approval_queue import ApprovalQueueItemOut, ApprovalQueueListResponse
from services.file_upload_service import (
    MIME_TO_EXT,
    read_bounded_file,
    storage_service,
    validate_and_sanitize_image,
)
from services.fuel_service import FuelService

MAX_SUBMISSION_IMAGE_BYTES = 5 * 1024 * 1024
ALLOWED_IMAGE_MIMES = frozenset({"image/jpeg", "image/png", "image/webp"})
GPS_VERIFIED_MAX_KM = 2.0


def _unwrap_session(uow_or_db: Any) -> AsyncSession:
    session = getattr(uow_or_db, "session", None) or getattr(uow_or_db, "_session", None)
    return session if session is not None else uow_or_db


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def to_approval_item_out(row: CopilotApprovalQueueItem) -> ApprovalQueueItemOut:
    return ApprovalQueueItemOut(
        id=str(row.id),
        company_id=row.company_id,
        submission_type=row.submission_type,
        status=row.status,
        driver_id=row.driver_id,
        vehicle_id=row.vehicle_id,
        trip_id=row.trip_id,
        source_channel=row.source_channel,
        draft_payload=row.draft_payload or {},
        attachment_document_id=row.attachment_document_id,
        attachment_sha256=row.attachment_sha256,
        bill_number=row.bill_number,
        audit_flags=list(row.audit_flags or []),
        rupee_impact_inr=int(row.rupee_impact_inr or 0),
        explanation=row.explanation,
        audit_metadata=row.audit_metadata,
        gps_lat=row.gps_lat,
        gps_lng=row.gps_lng,
        odometer_km=row.odometer_km,
        odometer_image_url=row.odometer_image_url,
        odometer_image_sha256=row.odometer_image_sha256,
        odometer_ocr_raw=row.odometer_ocr_raw,
        captured_lat=row.captured_lat,
        captured_lng=row.captured_lng,
        captured_at=row.captured_at,
        idempotency_key=row.idempotency_key,
        reviewed_by=row.reviewed_by,
        reviewed_at=row.reviewed_at,
        rejection_reason=row.rejection_reason,
        committed_entity_type=row.committed_entity_type,
        committed_entity_id=row.committed_entity_id,
        committed_event_id=str(row.committed_event_id) if row.committed_event_id else None,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def resolve_driver_assignment(
    session: AsyncSession,
    company_id: int,
    driver_id: int,
) -> tuple[Optional[int], Optional[int]]:
    """
    Resolve active trip_id and vehicle_id strictly from server-side DB records
    for the authenticated driver within company_id.
    """
    active_trip = (
        await session.execute(
            select(Trip)
            .where(
                Trip.company_id == company_id,
                Trip.driver_id == driver_id,
                Trip.status.in_([TripStatus.IN_PROGRESS, TripStatus.CREATED]),
            )
            .order_by(Trip.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    trip_id: Optional[int] = active_trip.id if active_trip else None
    vehicle_id: Optional[int] = active_trip.vehicle_id if active_trip else None

    if vehicle_id is None:
        assigned_vehicle = (
            await session.execute(
                select(Vehicle)
                .where(
                    Vehicle.company_id == company_id,
                    Vehicle.assigned_driver_id == driver_id,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if assigned_vehicle is not None:
            vehicle_id = assigned_vehicle.id

    return vehicle_id, trip_id


async def evaluate_gps_match(
    session: AsyncSession,
    company_id: int,
    vehicle_id: Optional[int],
    gps_lat: Optional[float],
    gps_lng: Optional[float],
) -> str:
    if vehicle_id is None or gps_lat is None or gps_lng is None:
        return "gps_unavailable"

    vcl = (
        await session.execute(
            select(VehicleCurrentLocation)
            .join(Vehicle, Vehicle.id == VehicleCurrentLocation.vehicle_id)
            .where(
                Vehicle.company_id == company_id,
                VehicleCurrentLocation.vehicle_id == vehicle_id,
            )
            .order_by(VehicleCurrentLocation.last_timestamp.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    if vcl is None or vcl.latitude is None or vcl.longitude is None:
        return "gps_unavailable"

    dist_km = _haversine_km(float(gps_lat), float(gps_lng), float(vcl.latitude), float(vcl.longitude))
    return "verified_within_2km" if dist_km <= GPS_VERIFIED_MAX_KM else "location_mismatch"


async def stage_submission_image(
    session: AsyncSession,
    *,
    company_id: int,
    uploaded_by_user_id: int,
    file: UploadFile,
    category: str,
) -> tuple[Document, str, Optional[str]]:
    raw_mime = (file.content_type or "").strip().lower()
    if raw_mime == "image/jpg":
        raw_mime = "image/jpeg"
    if raw_mime and raw_mime != "application/octet-stream" and raw_mime not in ALLOWED_IMAGE_MIMES:
        raise HTTPException(
            status_code=400,
            detail="Unsupported file type. Allowed formats: JPEG, PNG, WEBP.",
        )

    raw_bytes = await read_bounded_file(file, MAX_SUBMISSION_IMAGE_BYTES)
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded image file is empty.")

    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    sanitized_bytes, detected_mime = validate_and_sanitize_image(raw_bytes)
    if detected_mime not in ALLOWED_IMAGE_MIMES:
        raise HTTPException(
            status_code=400,
            detail="Unsupported image format. Allowed formats: JPEG, PNG, WEBP.",
        )
    if raw_mime and raw_mime != "application/octet-stream" and raw_mime != detected_mime:
        raise HTTPException(
            status_code=400,
            detail=f"Content-Type mismatch: header claims '{file.content_type}', actual content is '{detected_mime}'.",
        )

    object_path = await storage_service.upload_bytes(
        data=sanitized_bytes,
        folder="driver_submissions",
        content_type=detected_mime,
        company_id=company_id,
    )
    safe_ext = MIME_TO_EXT.get(detected_mime, ".jpg")
    raw_name = os.path.basename((file.filename or "").strip()) or f"submission{safe_ext}"

    doc = Document(
        id=uuid.uuid4(),
        company_id=company_id,
        original_filename=raw_name[:255],
        mime_type=detected_mime,
        storage_path=object_path,
        status=DocumentStorageStatus.STORED,
        category=category,
        uploaded_by=f"user_{uploaded_by_user_id}",
        document_metadata={"attachment_sha256": sha256, "source": "driver_submission"},
    )
    session.add(doc)
    await session.flush()

    preview_url = await storage_service.create_preview_signed_url_async(
        object_path,
        expected_company_id=company_id,
    )
    return doc, sha256, preview_url


class ApprovalQueueService:
    """Handles manager review, 1-tap approval commits, rejection, and WebSocket broadcasts."""

    def __init__(self, uow: Any, company_id: int):
        self.uow = uow
        self.session = _unwrap_session(uow)
        self.company_id = int(company_id)

    async def _commit(self) -> None:
        if hasattr(self.uow, "commit"):
            await self.uow.commit()
        else:
            await self.session.commit()
        try:
            from services.owner_today_service import invalidate_today_feed_cache
            await invalidate_today_feed_cache(self.company_id)
        except Exception:
            pass

    async def list_items(
        self,
        *,
        status_filter: Optional[str] = "PENDING",
        submission_type: Optional[str] = None,
        limit: int = 20,
    ) -> ApprovalQueueListResponse:
        stmt = (
            select(CopilotApprovalQueueItem)
            .where(CopilotApprovalQueueItem.company_id == self.company_id)
            .order_by(CopilotApprovalQueueItem.created_at.desc())
            .limit(min(max(1, int(limit)), 50))
        )
        if status_filter:
            stmt = stmt.where(CopilotApprovalQueueItem.status == status_filter.strip().upper())
        if submission_type:
            stmt = stmt.where(CopilotApprovalQueueItem.submission_type == submission_type.strip().upper())

        rows = (await self.session.execute(stmt)).scalars().all()
        items = [to_approval_item_out(r) for r in rows]
        return ApprovalQueueListResponse(items=items, total_count=len(items))

    async def _get_locked_item(self, item_id: str) -> CopilotApprovalQueueItem:
        try:
            item_uuid = uuid.UUID(str(item_id).strip())
        except (ValueError, TypeError):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval item not found.")

        stmt = select(CopilotApprovalQueueItem).where(
            CopilotApprovalQueueItem.id == item_uuid,
            CopilotApprovalQueueItem.company_id == self.company_id,
        )
        bind = self.session.get_bind()
        if bind is not None and bind.dialect.name != "sqlite":
            stmt = stmt.with_for_update()

        row = (await self.session.execute(stmt)).scalar_one_or_none()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval item not found.")
        return row

    async def approve_item(
        self,
        *,
        item_id: str,
        reviewer_user_id: int,
        overrides: Optional[dict[str, Any]] = None,
    ) -> ApprovalQueueItemOut:
        row = await self._get_locked_item(item_id)
        if row.status != "PENDING":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Approval item is already '{row.status}'.",
            )

        merged_overrides = overrides if isinstance(overrides, dict) else {}
        payload = dict(row.draft_payload or {})
        now = datetime.now(timezone.utc)

        committed_entity_type: Optional[str] = None
        committed_entity_id: Optional[str] = None
        committed_event_id: Optional[uuid.UUID] = None

        if row.submission_type == "FUEL_RECEIPT":
            committed_entity_type, committed_entity_id, committed_event_id = await self._commit_fuel_receipt(
                row=row,
                payload=payload,
                overrides=merged_overrides,
                reviewer_user_id=reviewer_user_id,
            )
        elif row.submission_type == "POD_UPLOAD":
            committed_entity_type, committed_entity_id, committed_event_id = await self._commit_pod_upload(
                row=row,
                payload=payload,
                overrides=merged_overrides,
                reviewer_user_id=reviewer_user_id,
                now=now,
            )
        else:
            committed_entity_type, committed_entity_id, committed_event_id = await self._commit_incident_or_update(
                row=row,
                payload=payload,
                overrides=merged_overrides,
                reviewer_user_id=reviewer_user_id,
                now=now,
            )

        if merged_overrides:
            payload = {**payload, **merged_overrides}
            row.draft_payload = payload

        row.status = "APPROVED"
        row.reviewed_by = reviewer_user_id
        row.reviewed_at = now
        row.committed_entity_type = committed_entity_type
        row.committed_entity_id = committed_entity_id
        row.committed_event_id = committed_event_id

        await self.session.flush()
        await self._commit()
        await self.session.refresh(row)

        out = to_approval_item_out(row)
        resolved_payload = {
            "id": out.id,
            "status": out.status,
            "rejection_reason": out.rejection_reason,
            "committed_event_id": out.committed_event_id,
            "committed_entity_type": out.committed_entity_type,
            "committed_entity_id": out.committed_entity_id,
        }
        await emit_ws_room_event(
            f"company:{self.company_id}:owners",
            "approval_queue.resolved",
            resolved_payload,
        )
        await emit_ws_room_event(
            f"company:{self.company_id}:driver:{row.driver_id}",
            "approval_queue.resolved",
            resolved_payload,
        )
        return out

    async def _commit_fuel_receipt(
        self,
        *,
        row: CopilotApprovalQueueItem,
        payload: dict[str, Any],
        overrides: dict[str, Any],
        reviewer_user_id: int,
    ) -> tuple[str, str, uuid.UUID]:
        eff = {**payload, **overrides}
        vehicle_id_raw = eff.get("vehicle_id") or eff.get("matched_vehicle_id") or row.vehicle_id
        if vehicle_id_raw is None:
            raise HTTPException(
                status_code=400,
                detail="Vehicle ID is required to approve a fuel receipt submission.",
            )
        vehicle_id = int(vehicle_id_raw)

        amount_raw = eff.get("amount_inr")
        liters_raw = eff.get("liters")
        rate_raw = eff.get("rate_per_liter")

        amount_inr = float(amount_raw) if amount_raw is not None else None
        liters = float(liters_raw) if liters_raw is not None else None
        rate_per_liter = float(rate_raw) if rate_raw is not None else None

        if liters is None and amount_inr is not None and rate_per_liter and rate_per_liter > 0:
            liters = round(amount_inr / rate_per_liter, 2)
        if liters is None or liters <= 0:
            raise HTTPException(status_code=400, detail="Valid fuel liters quantity is required.")

        if amount_inr is not None and amount_inr > 0:
            price_per_liter = round(amount_inr / liters, 4)
        elif rate_per_liter is not None and rate_per_liter >= 0:
            price_per_liter = rate_per_liter
        else:
            raise HTTPException(status_code=400, detail="Valid fuel amount or price per liter is required.")

        occurred_raw = eff.get("occurred_at")
        occurred_at: Optional[datetime] = None
        if isinstance(occurred_raw, datetime):
            occurred_at = occurred_raw
        elif isinstance(occurred_raw, str) and occurred_raw.strip():
            try:
                occurred_at = datetime.fromisoformat(occurred_raw.replace("Z", "+00:00"))
            except ValueError:
                occurred_at = None

        odometer_raw = (
            eff.get("odometer_km")
            if eff.get("odometer_km") is not None
            else (eff.get("odometer") if eff.get("odometer") is not None else row.odometer_km)
        )
        odometer_val = float(odometer_raw) if odometer_raw is not None else None

        fuel_service = FuelService(self.uow)
        fuel_tx, op_event = await fuel_service.create_transaction(
            company_id=self.company_id,
            created_by=reviewer_user_id,
            vehicle_id=vehicle_id,
            driver_id=row.driver_id,
            trip_id=row.trip_id,
            quantity_liters=liters,
            price_per_liter=price_per_liter,
            odometer=odometer_val,
            station=eff.get("pump_name") or eff.get("station"),
            occurred_at=occurred_at,
            receipt_document_id=row.attachment_document_id,
            receipt_sha256=row.attachment_sha256,
            idempotency_key=f"approval:{row.id}",
            source_channel=row.source_channel,
        )
        return "fuel_transaction", str(fuel_tx.id), op_event.id

    async def _attach_document_evidence(
        self,
        *,
        row: CopilotApprovalQueueItem,
        event_id: uuid.UUID,
        target_type: str,
        target_id: str,
    ) -> None:
        if not row.attachment_document_id:
            return
        try:
            doc_uuid = uuid.UUID(str(row.attachment_document_id))
        except (ValueError, TypeError):
            return
        doc = (
            await self.session.execute(
                select(Document).where(
                    Document.id == doc_uuid,
                    Document.company_id == self.company_id,
                )
            )
        ).scalar_one_or_none()
        if doc is None:
            return
        doc.target_type = target_type
        doc.target_id = target_id
        self.session.add(
            Evidence(
                event_id=event_id,
                evidence_type=EvidenceType.RECEIPT_DOCUMENT,
                source=row.source_channel,
                status=EvidenceStatus.COMPLETED,
                summary=f"{row.submission_type} attachment ({doc.original_filename})",
                raw_data={
                    "document_id": str(doc.id),
                    "path": doc.storage_path,
                    "attachment_sha256": row.attachment_sha256,
                },
            )
        )

    async def _commit_pod_upload(
        self,
        *,
        row: CopilotApprovalQueueItem,
        payload: dict[str, Any],
        overrides: dict[str, Any],
        reviewer_user_id: int,
        now: datetime,
    ) -> tuple[str, str, uuid.UUID]:
        eff = {**payload, **overrides}
        trip_id = row.trip_id or eff.get("trip_id")
        trip: Optional[Trip] = None
        if trip_id is not None:
            trip = (
                await self.session.execute(
                    select(Trip).where(Trip.id == int(trip_id), Trip.company_id == self.company_id)
                )
            ).scalar_one_or_none()

        committed_id = str(row.id)
        committed_type = "document"
        if trip is not None:
            existing_pod = (
                await self.session.execute(
                    select(ProofOfDelivery).where(
                        ProofOfDelivery.trip_id == trip.id,
                        ProofOfDelivery.company_id == self.company_id,
                    )
                )
            ).scalar_one_or_none()
            if existing_pod is None:
                pod = ProofOfDelivery(
                    trip_id=trip.id,
                    driver_id=row.driver_id,
                    company_id=self.company_id,
                    photos=[row.attachment_document_id] if row.attachment_document_id else [],
                    remarks=eff.get("remarks"),
                    receiver_name=eff.get("receiver_name"),
                )
                self.session.add(pod)
                await self.session.flush()
                committed_id = str(pod.id)
            else:
                committed_id = str(existing_pod.id)
            committed_type = "proof_of_delivery"
            if trip.status != TripStatus.COMPLETED:
                trip.status = TripStatus.COMPLETED
                trip.actual_end_time = now

        op_event = await OperationalEventRepository(self.session).record_in_transaction(
            company_id=self.company_id,
            event_type=EventType.TRIP_COMPLETED if trip is not None else EventType.DOCUMENT_UPLOADED,
            entity_type=EntityType.TRIP if trip is not None else EntityType.DOCUMENT,
            entity_id=str(trip.id if trip is not None else (row.attachment_document_id or row.id)),
            occurred_at=now,
            capture_method=CaptureMethod.API_INTEGRATION,
            verification_status=OESVerificationStatus.VERIFIED,
            created_by=f"user_{reviewer_user_id}",
            payload={
                "approval_queue_id": str(row.id),
                "driver_id": row.driver_id,
                "trip_id": trip.id if trip else None,
                "remarks": eff.get("remarks"),
                "receiver_name": eff.get("receiver_name"),
                "attachment_document_id": row.attachment_document_id,
            },
        )
        await self._attach_document_evidence(
            row=row,
            event_id=op_event.id,
            target_type=committed_type,
            target_id=committed_id,
        )
        return committed_type, committed_id, op_event.id

    async def _commit_incident_or_update(
        self,
        *,
        row: CopilotApprovalQueueItem,
        payload: dict[str, Any],
        overrides: dict[str, Any],
        reviewer_user_id: int,
        now: datetime,
    ) -> tuple[str, str, uuid.UUID]:
        eff = {**payload, **overrides}
        entity_type = EntityType.TRIP if row.trip_id else EntityType.DRIVER
        entity_id = str(row.trip_id or row.driver_id)
        op_event = await OperationalEventRepository(self.session).record_in_transaction(
            company_id=self.company_id,
            event_type=EventType.VALIDATION_SUCCEEDED,
            entity_type=entity_type,
            entity_id=entity_id,
            occurred_at=now,
            capture_method=CaptureMethod.API_INTEGRATION,
            verification_status=OESVerificationStatus.VERIFIED,
            created_by=f"user_{reviewer_user_id}",
            payload={
                "approval_queue_id": str(row.id),
                "submission_type": row.submission_type,
                "driver_id": row.driver_id,
                "vehicle_id": row.vehicle_id,
                "trip_id": row.trip_id,
                "details": eff,
            },
        )
        committed_type = row.submission_type.lower()
        committed_id = str(row.id)
        await self._attach_document_evidence(
            row=row,
            event_id=op_event.id,
            target_type=committed_type,
            target_id=committed_id,
        )
        return committed_type, committed_id, op_event.id

    async def reject_item(
        self,
        *,
        item_id: str,
        reviewer_user_id: int,
        rejection_reason: str,
    ) -> ApprovalQueueItemOut:
        row = await self._get_locked_item(item_id)
        if row.status != "PENDING":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Approval item is already '{row.status}'.",
            )

        now = datetime.now(timezone.utc)
        row.status = "REJECTED"
        row.reviewed_by = reviewer_user_id
        row.reviewed_at = now
        row.rejection_reason = rejection_reason.strip()

        await self.session.flush()
        await self._commit()
        await self.session.refresh(row)

        out = to_approval_item_out(row)
        resolved_payload = {
            "id": out.id,
            "status": out.status,
            "rejection_reason": out.rejection_reason,
            "committed_event_id": out.committed_event_id,
        }
        await emit_ws_room_event(
            f"company:{self.company_id}:owners",
            "approval_queue.resolved",
            resolved_payload,
        )
        await emit_ws_room_event(
            f"company:{self.company_id}:driver:{row.driver_id}",
            "approval_queue.resolved",
            resolved_payload,
        )
        return out
