"""
FleetGuard — Document Link Service (Stage-then-Link OCR Auto-Save Pipeline)

Deliberately isolated from `DocumentRepository` and `document_service` to avoid
circular imports. Handles:
1. Staging raw OCR uploads into `staging/{org_id}/{upload_id}.{ext}` and `staged_uploads`
2. Atomically promoting staged uploads to permanent entity paths and linking DB rows
3. Cleaning up expired unlinked `STAGED` uploads (>24h)
"""

from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database import bind_session_tenant
from models.document import Document, DocumentStorageStatus, DocumentVerificationStatus
from models.driver_domain import Driver
from models.expense_domain import Expense, VerificationStatus as ExpenseVerificationStatus
from models.staged_upload import StagedUpload
from models.vehicle_domain import Vehicle
from services.file_upload_service import MIME_TO_EXT, storage_service

logger = logging.getLogger("fleetguard.document_link")


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _ext_from_path_or_mime(path: Optional[str], mime_type: Optional[str]) -> str:
    if path:
        _, ext = os.path.splitext(path.strip())
        if ext and len(ext) <= 6 and ext[1:].isalnum():
            return ext.lower()
    return MIME_TO_EXT.get((mime_type or "").lower(), ".jpg")


async def stage_ocr_upload(
    db: AsyncSession,
    *,
    org_id: int,
    user_id: Optional[int],
    doc_category: str,
    file_bytes: Optional[bytes] = None,
    mime_type: str = "image/jpeg",
    ocr_payload: Optional[dict[str, Any]] = None,
    existing_storage_path: Optional[str] = None,
    ttl_hours: int = 24,
) -> dict[str, Any]:
    """
    Stage an OCR upload in `staging/{org_id}/{upload_id}.{ext}` and record a
    `STAGED` row in `staged_uploads`.
    """
    await bind_session_tenant(db, org_id)

    upload_id = uuid.uuid4()
    now = _utcnow()
    expires_at = now + timedelta(hours=ttl_hours)

    if existing_storage_path:
        storage_path = existing_storage_path.strip()
        size_bytes = len(file_bytes) if file_bytes else 0
        final_mime = mime_type or "image/jpeg"
    else:
        if not file_bytes:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")
        ext = MIME_TO_EXT.get((mime_type or "").lower(), ".jpg")
        target_path = f"staging/{int(org_id)}/{upload_id.hex}{ext}"
        storage_path, size_bytes, final_mime, _sha = await storage_service.upload_bytes_to_exact_path(
            data=file_bytes,
            object_path=target_path,
            content_type=mime_type or "image/jpeg",
            expected_company_id=org_id,
        )

    staged = StagedUpload(
        id=upload_id,
        org_id=int(org_id),
        uploaded_by_user_id=user_id,
        doc_category=doc_category.strip().upper(),
        storage_path=storage_path,
        mime_type=final_mime,
        file_size_bytes=size_bytes,
        ocr_payload=ocr_payload,
        status="STAGED",
        created_at=now,
        expires_at=expires_at,
    )
    db.add(staged)
    await db.flush()

    preview_url = storage_service.create_preview_signed_url(
        storage_path,
        expires_in=900,
        expected_company_id=org_id,
    ) or storage_path

    return {
        "upload_id": str(upload_id),
        "storage_path": storage_path,
        "preview_url": preview_url,
        "expires_at": expires_at.isoformat(),
    }


async def promote_staged_upload(
    db: AsyncSession,
    org_id: int,
    upload_id: str,
    entity_type: str,
    entity_id: Any,
    doc_type: str,
    *,
    trip_id: Optional[int] = None,
    uploaded_by: Optional[str] = None,
    expiry_date: Optional[str] = None,
    document_number: Optional[str] = None,
) -> Document:
    """
    Validate a staged upload belongs to `org_id` and is `STAGED`, move its object
    from `staging/` to its permanent folder, insert the linked `Document` row,
    update the entity URL column (`rc_url`, KYC URL, or `expenses.receipt_url`),
    and mark `staged_uploads.status = 'LINKED'` in the caller's transaction.
    """
    await bind_session_tenant(db, org_id)

    try:
        upload_uuid = uuid.UUID(str(upload_id).strip())
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid staged upload_id format.",
        )

    staged = (
        await db.execute(
            select(StagedUpload).where(
                StagedUpload.id == upload_uuid,
                StagedUpload.org_id == int(org_id),
            )
        )
    ).scalar_one_or_none()
    if staged is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Staged upload not found for this organization.",
        )

    if staged.status == "LINKED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Staged upload has already been linked.",
        )
    if staged.status != "STAGED" or _as_utc(staged.expires_at) <= _utcnow():
        staged.status = "EXPIRED"
        await db.flush()
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Staged upload has expired. Please re-upload the document.",
        )

    norm_entity_type = entity_type.strip().upper()
    norm_doc_type = doc_type.strip().upper()
    ext = _ext_from_path_or_mime(staged.storage_path, staged.mime_type)
    file_uuid = uuid.uuid4().hex

    doc_target_type = norm_entity_type
    doc_target_id = str(entity_id)
    doc_group = "COMPLIANCE"
    veh_id: Optional[int] = None
    drv_id: Optional[int] = None
    linked_trip_id: Optional[int] = int(trip_id) if trip_id is not None else None

    if norm_entity_type == "VEHICLE":
        veh_id = int(entity_id)
        if norm_doc_type in ("INSURANCE", "FITNESS", "PUC", "PERMIT"):
            doc_group = "COMPLIANCE"
            doc_slug = norm_doc_type.lower()
            dest_path = f"{int(org_id)}/vehicles/{veh_id}/compliance/{doc_slug}_{file_uuid}{ext}"
        else:
            doc_group = "REGISTRATION"
            dest_path = f"{int(org_id)}/vehicles/{veh_id}/rc/{file_uuid}{ext}"
    elif norm_entity_type == "DRIVER":
        drv_id = int(entity_id)
        doc_group = "IDENTITY"
        doc_slug = norm_doc_type.lower().replace(" ", "_")
        dest_path = f"{int(org_id)}/drivers/{drv_id}/kyc/{doc_slug}_{file_uuid}{ext}"
    elif norm_entity_type in ("EXPENSE", "RECEIPT"):
        doc_group = "FINANCIAL"
        if linked_trip_id is not None:
            doc_target_type = "TRIP"
            doc_target_id = str(linked_trip_id)
            dest_path = f"{int(org_id)}/trips/{linked_trip_id}/receipts/{file_uuid}{ext}"
        else:
            doc_target_type = "EXPENSE"
            doc_target_id = str(entity_id)
            dest_path = f"{int(org_id)}/expenses/{entity_id}/receipts/{file_uuid}{ext}"
    else:
        dest_path = f"{int(org_id)}/{norm_entity_type.lower()}/{entity_id}/{file_uuid}{ext}"

    # Move storage object from staging/ to permanent location (skip external mock URLs)
    src_path = staged.storage_path.strip()
    if not (src_path.startswith("http://") or src_path.startswith("https://")):
        dest_path = await storage_service.move_object(
            src_path,
            dest_path,
            expected_company_id=org_id,
        )
    else:
        dest_path = src_path

    doc_row = Document(
        id=uuid.uuid4(),
        original_filename=f"{norm_doc_type.lower()}{ext}",
        mime_type=staged.mime_type or "image/jpeg",
        storage_path=dest_path,
        status=DocumentStorageStatus.AVAILABLE,
        verification_status=DocumentVerificationStatus.PENDING,
        uploaded_by=uploaded_by or (f"user_{staged.uploaded_by_user_id}" if staged.uploaded_by_user_id else "system"),
        company_id=int(org_id),
        name=f"{norm_doc_type.replace('_', ' ').title()}",
        category=norm_doc_type,
        expiry_date=expiry_date,
        document_number=document_number,
        is_non_expiring=(norm_doc_type in ("RC", "AADHAAR", "RECEIPT", "AADHAAR_FRONT", "AADHAAR_BACK") and not expiry_date),
        non_expiring_justification=(
            "Auto-linked from staged OCR upload"
            if (norm_doc_type in ("RC", "AADHAAR", "RECEIPT", "AADHAAR_FRONT", "AADHAAR_BACK") and not expiry_date)
            else None
        ),
        document_metadata=staged.ocr_payload,
        target_id=doc_target_id,
        target_type=doc_target_type,
        trip_id=linked_trip_id,
        driver_id=drv_id,
        vehicle_id=veh_id,
        document_group=doc_group,
        file_size=staged.file_size_bytes,
        is_current=True,
        document_status="UPLOADED",
    )
    db.add(doc_row)

    # Update domain entity columns cleanly
    if norm_entity_type == "VEHICLE" and veh_id is not None:
        veh = await db.get(Vehicle, veh_id)
        if veh and veh.company_id == int(org_id):
            if norm_doc_type == "INSURANCE":
                veh.insurance_url = dest_path
            elif norm_doc_type == "FITNESS":
                veh.fitness_url = dest_path
            elif norm_doc_type == "PUC":
                veh.puc_url = dest_path
            elif norm_doc_type == "PERMIT":
                veh.permit_url = dest_path
            else:
                veh.rc_url = dest_path
    elif norm_entity_type == "DRIVER" and drv_id is not None:
        drv = await db.get(Driver, drv_id)
        if drv and drv.company_id == int(org_id):
            if norm_doc_type in ("DL", "LICENSE_FRONT"):
                drv.license_front_url = dest_path
            elif norm_doc_type == "LICENSE_BACK":
                drv.license_back_url = dest_path
            elif norm_doc_type in ("AADHAAR", "AADHAAR_FRONT"):
                drv.aadhaar_front_url = dest_path
            elif norm_doc_type == "AADHAAR_BACK":
                drv.aadhaar_back_url = dest_path
            elif norm_doc_type == "SELFIE":
                drv.selfie_url = dest_path
    elif norm_entity_type in ("EXPENSE", "RECEIPT"):
        exp = await db.get(Expense, int(entity_id))
        if exp and exp.company_id == int(org_id):
            exp.receipt_reference = dest_path
            exp.receipt_url = dest_path
            if staged.ocr_payload and not exp.ocr_data:
                exp.ocr_data = staged.ocr_payload
                exp.verification_status = ExpenseVerificationStatus.OCR_SUCCESS

    staged.status = "LINKED"
    staged.linked_entity_type = norm_entity_type
    staged.linked_entity_id = str(entity_id)
    staged.storage_path = dest_path

    await db.flush()
    return doc_row


async def cleanup_expired_staged_uploads(db: AsyncSession) -> int:
    """
    Delete unlinked `STAGED` uploads past their 24h TTL and remove their
    objects from `staging/`.
    """
    now = _utcnow()
    expired_rows = (
        await db.execute(
            select(StagedUpload).where(
                StagedUpload.status == "STAGED",
                StagedUpload.expires_at <= now,
            )
        )
    ).scalars().all()

    cleaned = 0
    for row in expired_rows:
        if row.storage_path and not row.storage_path.startswith("http"):
            await storage_service.delete_file(row.storage_path)
        await db.delete(row)
        cleaned += 1

    if cleaned:
        await db.flush()
    return cleaned
