"""
FleetGuard — Document API Router

Exposes endpoints for the Document Ingestion Framework.
Allows clients to upload documents and query their processing status.
"""

import os
import json
import uuid
from typing import Optional, Dict, Any
from datetime import datetime, timedelta, timezone
import random

from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException, Query, Response, status, Request
from sqlalchemy.ext.asyncio import AsyncSession
import logging

from utils.rate_limiter import limiter

logger = logging.getLogger("fleetguard.routers.documents")

from database import get_db
from models.document import DocumentStorageStatus, Document, DocumentVerificationStatus
from models.notification import NotificationCategory
from services.auth_service import requires_role
from schemas.document import (
    DocumentResponse,
    DocumentUpdate,
    DocumentMetadataPatchRequest,
    DocumentVerifyRequest,
    DocumentExpiryConfigUpdate,
    DocumentExpiryConfigResponse,
    DocumentReassignRequest,
    DOCUMENT_CATEGORIES_MAP,
    CategoriesResponse,
    CategoryItem,
    PermitEntityCreate,
    PermitEntityUpdate,
    PermitEntityResponse,
)
from services.document_service import DocumentService, DocumentNotFound, enrich_document_response
from services.document_taxonomy import is_trip_specific_category, resolve_document_group
from services.document_expiry_service import (
    DocumentExpiryService,
    validate_expiry_or_raise,
    compute_expiry_status,
    parse_date_safe,
)
from services.file_upload_service import read_bounded_file, MAX_OCR_FILE_SIZE_BYTES
from services.realtime_sync import emit_realtime_notification
from routers.auth import get_current_user
from services.auth_service import require_any_permission, require_permission
from services.subscription_service import require_feature
from models.user import User, UserRole
from sqlalchemy import select, desc, or_, and_, func
from models.driver_domain import Driver, VerificationStatus
from models.vehicle_domain import Vehicle
from models.permit_entity import PermitEntity
from models.trip_domain import Trip

router = APIRouter(
    prefix="/api/v1/documents",
    tags=["documents"],
    dependencies=[Depends(require_feature("document_management"))],
)


def get_document_service(db: AsyncSession = Depends(get_db)) -> DocumentService:
    """Dependency provider for DocumentService."""
    return DocumentService(db)


def _require_company_id(current_user: User) -> int:
    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active company context is required for document operations.",
        )
    return int(current_user.company_id)


async def _require_documents_read_or_driver_self(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    if current_user.role == UserRole.DRIVER or getattr(current_user, "user_type", None) == "DRIVER":
        return current_user
    checker = require_permission("documents.view")
    return await checker(user=current_user, db=db)


@router.get(
    "/categories",
    response_model=dict[str, list[CategoryItem]],
    summary="Get document categories by entity type",
)
async def get_document_categories(
    entity_type: Optional[str] = None,
    current_user: User = Depends(get_current_user),
):
    """
    Returns entity-specific document categories.
    Supported entity_type values: vehicle, driver, permit_entity (or permit/company).
    If omitted, returns all categories grouped by entity type.
    """
    if entity_type:
        norm_type = entity_type.lower()
        if norm_type in ("permit", "company", "permit_entity"):
            norm_type = "permit_entity"
        elif norm_type in ("vehicles", "vehicle"):
            norm_type = "vehicle"
        elif norm_type in ("drivers", "driver"):
            norm_type = "driver"
        elif norm_type in ("trips", "trip"):
            norm_type = "trip"
        
        categories = DOCUMENT_CATEGORIES_MAP.get(norm_type, DOCUMENT_CATEGORIES_MAP["vehicle"])
        return {norm_type: [CategoryItem(**c) for c in categories]}
    
    return {
        k: [CategoryItem(**c) for c in v]
        for k, v in DOCUMENT_CATEGORIES_MAP.items()
    }


@router.get(
    "/permit-entities",
    response_model=list[PermitEntityResponse],
    summary="List permit & license entities for company",
)
async def list_permit_entities(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("documents.view")),
):
    """
    List all corporate/branch entities for permits and licenses for the current user's company.
    Always includes a default Company General Permits entity.
    """
    company_id = _require_company_id(current_user)
    stmt = select(PermitEntity).where(
        PermitEntity.company_id == company_id,
        PermitEntity.status != "ARCHIVED"
    ).order_by(PermitEntity.id.asc())
    result = await db.execute(stmt)
    entities = list(result.scalars().all())

    # Count documents for each entity
    doc_stmt = select(
        Document.target_id,
        func.count(Document.id).label("doc_count")
    ).where(
        Document.company_id == company_id,
        func.lower(Document.target_type).in_(["permit", "permit_entity", "company"])
    ).group_by(Document.target_id)
    doc_res = await db.execute(doc_stmt)
    doc_counts = {str(row[0]): row[1] for row in doc_res.fetchall() if row[0] is not None}

    # Also count company general permit docs (target_id is 'company' or None or '0')
    general_doc_count = sum(cnt for tid, cnt in doc_counts.items() if tid in ("company", "0", "None", str(company_id)))

    # If default entity not present in DB, prepend synthetic default company entity
    has_default = any(e.name == "Company General Permits" or e.entity_type == "Company" for e in entities)
    response_entities = []

    if not has_default:
        default_entity = PermitEntity(
            id=0,
            company_id=company_id,
            name="Company General Permits",
            entity_type="Company",
            registration_number="Fleet Corporate",
            description="Fleet-wide corporate regulatory filings, GST, and trade licenses",
            status="ACTIVE",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc)
        )
        resp = PermitEntityResponse.model_validate(default_entity)
        resp.document_count = general_doc_count
        response_entities.append(resp)

    for e in entities:
        resp = PermitEntityResponse.model_validate(e)
        count = doc_counts.get(str(e.id), 0)
        if e.entity_type == "Company" or e.name == "Company General Permits":
            count = max(count, general_doc_count)
        resp.document_count = count
        response_entities.append(resp)

    return response_entities


@router.post(
    "/permit-entities",
    response_model=PermitEntityResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new permit entity",
)
async def create_permit_entity(
    payload: PermitEntityCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("documents.upload", "documents.verify", "documents.approve")),
):
    """
    Create a new compliance/permit entity (Branch, Transport Office, Business Unit, etc.).
    """
    if current_user.role == UserRole.DRIVER:
        raise HTTPException(status_code=403, detail="Drivers cannot create permit entities")

    company_id = _require_company_id(current_user)
    new_entity = PermitEntity(
        company_id=company_id,
        name=payload.name,
        entity_type=payload.entity_type,
        registration_number=payload.registration_number,
        description=payload.description,
        contact_person=payload.contact_person,
        contact_number=payload.contact_number,
        address=payload.address,
        expiry_date=payload.expiry_date,
        status=payload.status or "ACTIVE",
    )
    db.add(new_entity)
    await db.commit()
    await db.refresh(new_entity)
    resp = PermitEntityResponse.model_validate(new_entity)
    resp.document_count = 0
    return resp


@router.put(
    "/permit-entities/{entity_id}",
    response_model=PermitEntityResponse,
    summary="Update a permit entity",
)
async def update_permit_entity(
    entity_id: int,
    payload: PermitEntityUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("documents.upload", "documents.verify", "documents.approve")),
):
    if current_user.role == UserRole.DRIVER:
        raise HTTPException(status_code=403, detail="Drivers cannot update permit entities")

    company_id = _require_company_id(current_user)
    entity = await db.get(PermitEntity, entity_id)
    if not entity or (current_user.role != UserRole.SUPER_ADMIN and entity.company_id != company_id):
        raise HTTPException(status_code=404, detail="Permit entity not found")

    update_data = payload.model_dump(exclude_unset=True)
    for field, val in update_data.items():
        if hasattr(entity, field):
            setattr(entity, field, val)

    entity.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(entity)
    return PermitEntityResponse.model_validate(entity)


@router.delete(
    "/permit-entities/{entity_id}",
    status_code=status.HTTP_200_OK,
    summary="Archive or delete a permit entity",
)
async def delete_permit_entity(
    entity_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("documents.delete", "documents.approve")),
):
    if current_user.role == UserRole.DRIVER:
        raise HTTPException(status_code=403, detail="Drivers cannot delete permit entities")

    company_id = _require_company_id(current_user)
    entity = await db.get(PermitEntity, entity_id)
    if not entity or (current_user.role != UserRole.SUPER_ADMIN and entity.company_id != company_id):
        raise HTTPException(status_code=404, detail="Permit entity not found")

    entity.status = "ARCHIVED"
    await db.commit()
    return {"message": "Permit entity archived successfully", "id": entity_id}


@router.get("/expiry/summary", summary="Get company document expiry dashboard metrics")
async def get_document_expiry_summary(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("documents.view")),
):
    company_id = _require_company_id(current_user)
    svc = DocumentExpiryService(db)
    summary = await svc.get_expiry_summary(company_id)
    await db.commit()
    return summary


@router.get("/expiry/config", response_model=DocumentExpiryConfigResponse, summary="Get expiry reminder settings")
async def get_document_expiry_config(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("documents.view")),
):
    company_id = _require_company_id(current_user)
    svc = DocumentExpiryService(db)
    cfg = await svc.get_or_create_config(company_id)
    await db.commit()
    return cfg


@router.put("/expiry/config", response_model=DocumentExpiryConfigResponse, summary="Update expiry reminder settings")
async def update_document_expiry_config(
    payload: DocumentExpiryConfigUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("documents.verify", "documents.approve")),
):
    if current_user.role == UserRole.DRIVER:
        raise HTTPException(status_code=403, detail="Drivers cannot modify company expiry alert settings.")
    company_id = _require_company_id(current_user)
    svc = DocumentExpiryService(db)
    res_cfg = await svc.update_config(
        company_id=company_id,
        reminder_days=payload.reminder_days,
        auto_notify_driver=payload.auto_notify_driver,
        auto_notify_owner=payload.auto_notify_owner,
        actor=f"{current_user.full_name} (#{current_user.id})",
    )
    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=company_id,
        actor_user=current_user,
        action="EXPIRY_CONFIG_UPDATED",
        category="COMPANY_SETTINGS",
        resource_type="EXPIRY_CONFIG",
        resource_id=str(company_id),
        new_value={"reminder_days": payload.reminder_days, "auto_notify_driver": payload.auto_notify_driver},
    )
    await db.commit()
    return res_cfg


@router.post("/expiry/sweep", summary="Evaluate expiring documents and send threshold alerts")
async def trigger_document_expiry_sweep(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("documents.verify", "documents.approve")),
):
    if current_user.role == UserRole.DRIVER:
        raise HTTPException(status_code=403, detail="Only admins or managers can trigger expiry sweeps.")
    svc = DocumentExpiryService(db)
    return await svc.sweep_expiry_alerts(company_id=current_user.company_id)


@router.post(
    "",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a new document",
)
@limiter.limit("30/minute")
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    name: Optional[str] = Form(None),
    category: Optional[str] = Form(None),
    expiry_date: Optional[str] = Form(None),
    document_number: Optional[str] = Form(None),
    issue_date: Optional[str] = Form(None),
    issuing_authority: Optional[str] = Form(None),
    is_non_expiring: bool = Form(False),
    non_expiring_justification: Optional[str] = Form(None),
    metadata: Optional[str] = Form(None),
    target_id: Optional[str] = Form(None),
    target_type: Optional[str] = Form(None),
    trip_id: Optional[int] = Form(None),
    service: DocumentService = Depends(get_document_service),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Upload a physical document to the authoritative repository.
    Enforces strict separation between permanent Driver documents and Trip documents,
    plus mandatory expiry_date on Vehicle/Driver/Permit compliance docs.
    """
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File must have a filename."
        )

    user_id_str = str(current_user.id)
    norm_target_type = target_type.strip().upper() if target_type else None
    norm_cat = category.strip() if category else None

    if trip_id is not None:
        norm_target_type = "TRIP"
        target_id = str(trip_id)

    # Reject placing trip-specific artifacts (LR, POD, signatures, invoices, delivery photos) under DRIVER
    if norm_target_type == "DRIVER" and is_trip_specific_category(norm_cat):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Trip-specific documents (LR, POD, signatures, delivery photos, invoices) must be linked to a trip (target_type='TRIP' / trip_id), not a driver profile.",
        )

    effective_non_expiring = bool(is_non_expiring)
    effective_justification = non_expiring_justification
    if norm_target_type == "TRIP" and not expiry_date:
        effective_non_expiring = True
        effective_justification = effective_justification or "Trip operational document"

    norm_expiry, norm_issue = validate_expiry_or_raise(
        expiry_date=expiry_date,
        issue_date=issue_date,
        is_non_expiring=effective_non_expiring,
        non_expiring_justification=effective_justification,
        user_role=current_user.role if norm_target_type != "TRIP" else UserRole.COMPANY_ADMIN,
    )

    parsed_meta: Optional[Dict[str, Any]] = None
    if metadata and metadata.strip():
        try:
            loaded = json.loads(metadata)
            if isinstance(loaded, dict):
                parsed_meta = loaded
        except json.JSONDecodeError:
            raise HTTPException(status_code=422, detail="Invalid JSON in document metadata field.")

    if current_user.role == UserRole.DRIVER:
        drv_res = await db.execute(select(Driver).where(Driver.user_id == current_user.id))
        own_driver = drv_res.scalar_one_or_none()
        if not own_driver:
            raise HTTPException(status_code=403, detail="No driver profile linked to user.")
        if norm_target_type == "TRIP":
            if not target_id or not str(target_id).isdigit():
                raise HTTPException(status_code=400, detail="Valid trip_id is required for trip documents.")
            trp = await db.get(Trip, int(target_id))
            if not trp or trp.company_id != own_driver.company_id or trp.driver_id != own_driver.id:
                raise HTTPException(status_code=403, detail="Drivers can only upload documents to their own assigned trips.")
        else:
            if norm_target_type and norm_target_type != "DRIVER":
                raise HTTPException(status_code=403, detail="Drivers can only upload documents for their own driver profile or assigned trips.")
            if target_id and str(target_id) != str(own_driver.id):
                raise HTTPException(status_code=403, detail="Drivers cannot upload documents for another driver.")
            norm_target_type = "DRIVER"
            target_id = str(own_driver.id)

    resolved_trip_id = int(target_id) if (norm_target_type == "TRIP" and target_id and str(target_id).isdigit()) else trip_id
    if target_id and norm_target_type and str(target_id).isdigit() and current_user.role != UserRole.SUPER_ADMIN:
        tid = int(target_id)
        if norm_target_type == "DRIVER":
            drv = await db.get(Driver, tid)
            if not drv or drv.company_id != current_user.company_id:
                raise HTTPException(status_code=403, detail="Target driver does not belong to your company")
        elif norm_target_type == "VEHICLE":
            veh = await db.get(Vehicle, tid)
            if not veh or veh.company_id != current_user.company_id:
                raise HTTPException(status_code=403, detail="Target vehicle does not belong to your company")
        elif norm_target_type == "TRIP":
            trp = await db.get(Trip, tid)
            if not trp or trp.company_id != current_user.company_id:
                raise HTTPException(status_code=403, detail="Target trip does not belong to your company")
    try:
        doc_resp = await service.upload_document(
            file=file,
            uploaded_by=user_id_str,
            company_id=current_user.company_id,
            name=name,
            category=norm_cat,
            expiry_date=norm_expiry,
            document_number=document_number.strip() if document_number else None,
            issue_date=norm_issue,
            issuing_authority=issuing_authority.strip() if issuing_authority else None,
            is_non_expiring=effective_non_expiring,
            non_expiring_justification=effective_justification.strip() if effective_justification else None,
            non_expiring_authorized_by=f"{current_user.role.value}:{current_user.id}" if effective_non_expiring else None,
            document_metadata=parsed_meta,
            target_id=target_id,
            target_type=norm_target_type,
            trip_id=resolved_trip_id,
        )

        # Propagate expiry & URL to linked domain model (Vehicle / Driver / PermitEntity)
        if norm_target_type == "VEHICLE" and target_id and str(target_id).isdigit() and norm_expiry:
            veh = await db.get(Vehicle, int(target_id))
            if veh and veh.company_id == current_user.company_id:
                exp_dt = parse_date_safe(norm_expiry)
                cat_up = (norm_cat or "").upper()
                if "INSURANCE" in cat_up:
                    veh.insurance_expiry = exp_dt
                elif "PUC" in cat_up:
                    veh.puc_expiry = exp_dt
                elif "FITNESS" in cat_up:
                    veh.fitness_expiry = exp_dt
                elif "PERMIT" in cat_up:
                    veh.permit_expiry = exp_dt
                db.add(veh)
        elif norm_target_type == "DRIVER" and target_id and str(target_id).isdigit() and norm_expiry:
            if norm_cat and ("LICENSE" in norm_cat.upper() or "DL" in norm_cat.upper()):
                drv = await db.get(Driver, int(target_id))
                if drv and drv.company_id == current_user.company_id:
                    drv.license_valid_until = parse_date_safe(norm_expiry)
                    db.add(drv)
        elif norm_target_type in ("PERMIT", "PERMIT_ENTITY") and target_id and str(target_id).isdigit() and norm_expiry:
            pe = await db.get(PermitEntity, int(target_id))
            if pe and pe.company_id == current_user.company_id:
                pe.expiry_date = norm_expiry
                db.add(pe)

        if current_user.company_id:
            await emit_realtime_notification(
                db,
                company_id=current_user.company_id,
                category=NotificationCategory.SYSTEM,
                title=f"Document Uploaded: {name or file.filename}",
                description=(
                    f"Category: {norm_cat or 'General'} | Expiry: {norm_expiry or 'Non-Expiring'}"
                ),
                event_type="document_uploaded",
                payload={"document_id": str(doc_resp.id), "category": norm_cat, "expiry_date": norm_expiry},
                reference_type="document",
                reference_id=str(doc_resp.id),
                action_url="/dashboard/documents",
            )
            from services.audit_service import record_audit_event
            await record_audit_event(
                db,
                company_id=current_user.company_id,
                actor_user=current_user,
                action="DOCUMENT_UPLOADED",
                category="DOCUMENTS_COMPLIANCE",
                resource_type="DOCUMENT",
                resource_id=str(doc_resp.id),
                resource_name=name or file.filename,
                new_value={"category": norm_cat, "expiry_date": norm_expiry, "target_type": norm_target_type},
            )
        await db.commit()
        return doc_resp
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Document upload failed unexpectedly: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Upload failed due to an internal server error"
        )


@router.patch(
    "/{document_id}",
    response_model=DocumentResponse,
    summary="Update document metadata and expiry date",
)
async def update_document_metadata(
    document_id: uuid.UUID,
    payload: DocumentMetadataPatchRequest,
    service: DocumentService = Depends(get_document_service),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update document metadata and enforce mandatory expiry date rules."""
    if current_user.role == UserRole.DRIVER:
        raise HTTPException(status_code=403, detail="Drivers cannot alter verified document metadata directly.")

    existing = await db.get(Document, document_id)
    if not existing or (current_user.role != UserRole.SUPER_ADMIN and existing.company_id != current_user.company_id):
        raise HTTPException(status_code=404, detail="Document not found")

    target_is_non_exp = payload.is_non_expiring if payload.is_non_expiring is not None else existing.is_non_expiring
    target_exp = payload.expiry_date if payload.expiry_date is not None else existing.expiry_date
    target_issue = payload.issue_date if payload.issue_date is not None else existing.issue_date
    target_just = payload.non_expiring_justification if payload.non_expiring_justification is not None else existing.non_expiring_justification

    norm_exp, norm_issue = validate_expiry_or_raise(
        expiry_date=target_exp,
        issue_date=target_issue,
        is_non_expiring=bool(target_is_non_exp),
        non_expiring_justification=target_just,
        user_role=current_user.role,
    )

    update_payload = DocumentUpdate(
        name=payload.name,
        category=payload.category,
        expiry_date=norm_exp,
        document_number=payload.document_number,
        issue_date=norm_issue,
        issuing_authority=payload.issuing_authority,
        is_non_expiring=target_is_non_exp,
        non_expiring_justification=target_just if target_is_non_exp else None,
        non_expiring_authorized_by=f"{current_user.role.value}:{current_user.id}" if target_is_non_exp else None,
        document_metadata=payload.document_metadata,
    )
    updated_doc = await service._repo.update(
        document_id,
        update_payload,
        company_id=None if current_user.role == UserRole.SUPER_ADMIN else current_user.company_id,
    )
    if target_is_non_exp:
        updated_doc.expiry_date = None
    await db.commit()
    await db.refresh(updated_doc)
    from services.file_upload_service import storage_service
    return enrich_document_response(
        updated_doc,
        storage_service.create_signed_url(updated_doc.storage_path, expected_company_id=updated_doc.company_id),
    )


async def _assert_driver_document_access(
    db: AsyncSession,
    current_user: User,
    doc: Any,
) -> None:
    """Enforce strict driver scoping for single-document access (own KYC or own assigned trip)."""
    if current_user.role != UserRole.DRIVER:
        return
    user_id_str = str(current_user.id)
    driver_res = await db.execute(select(Driver).where(Driver.user_id == current_user.id))
    driver = driver_res.scalar_one_or_none()
    allowed_targets = {user_id_str}
    allowed_uploaders = {user_id_str}
    if driver:
        allowed_targets.add(str(driver.id))
        allowed_uploaders.add(f"driver_{driver.id}")

    is_owner = (doc.uploaded_by in allowed_uploaders)
    is_driver_target = ((doc.target_type or "").lower() == "driver" and doc.target_id in allowed_targets)
    is_assigned_trip = False
    if getattr(doc, "trip_id", None) and driver:
        trp = await db.get(Trip, doc.trip_id)
        if trp and trp.company_id == driver.company_id and trp.driver_id == driver.id:
            is_assigned_trip = True
    if not (is_owner or is_driver_target or is_assigned_trip):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: Drivers can only access their own documents or assigned trip documents.",
        )


@router.get(
    "/manual-review/queue",
    response_model=list[DocumentResponse],
    summary="List legacy documents flagged for manual trip assignment",
)
async def list_manual_review_documents(
    service: DocumentService = Depends(get_document_service),
    current_user: User = Depends(require_permission("documents.view")),
):
    company_id = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    return await service.list_documents(
        company_id=company_id,
        needs_manual_review=True,
        include_superseded=False,
        exclude_trip_from_driver=False,
        limit=200,
    )


@router.get(
    "/{document_id}",
    response_model=DocumentResponse,
    summary="Get document by ID",
)
async def get_document(
    document_id: uuid.UUID,
    service: DocumentService = Depends(get_document_service),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_documents_read_or_driver_self),
):
    """Retrieve metadata and signed URL of a specific document."""
    try:
        company_scope = None if current_user.role == UserRole.SUPER_ADMIN else current_user.company_id
        doc = await service.get_document(document_id, company_id=company_scope)
        await _assert_driver_document_access(db, current_user, doc)
        return doc
    except DocumentNotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )


@router.get(
    "/{document_id}/preview",
    summary="Stream authenticated document inline for preview",
)
async def preview_document(
    document_id: uuid.UUID,
    service: DocumentService = Depends(get_document_service),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_documents_read_or_driver_self),
):
    """Stream document bytes inline after strict multi-tenant and RBAC verification."""
    try:
        company_scope = None if current_user.role == UserRole.SUPER_ADMIN else current_user.company_id
        doc, content = await service.download_document_bytes(document_id, company_id=company_scope)
        await _assert_driver_document_access(db, current_user, doc)
        safe_name = os.path.basename(doc.original_filename or f"document_{document_id}").replace('"', "")
        return Response(
            content=content,
            media_type=doc.mime_type or "application/pdf",
            headers={
                "Content-Disposition": f'inline; filename="{safe_name}"',
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )
    except DocumentNotFound as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.get(
    "/{document_id}/download",
    summary="Download document as attachment with audit logging",
)
async def download_document(
    document_id: uuid.UUID,
    service: DocumentService = Depends(get_document_service),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_documents_read_or_driver_self),
):
    """Download document bytes with Content-Disposition attachment and audit trail."""
    try:
        company_scope = None if current_user.role == UserRole.SUPER_ADMIN else current_user.company_id
        doc, content = await service.download_document_bytes(document_id, company_id=company_scope)
        await _assert_driver_document_access(db, current_user, doc)
        if doc.company_id:
            from services.audit_service import record_audit_event
            await record_audit_event(
                db,
                company_id=doc.company_id,
                actor_user=current_user,
                action="DOCUMENT_DOWNLOADED",
                category="DOCUMENTS_COMPLIANCE",
                resource_type="DOCUMENT",
                resource_id=str(doc.id),
                resource_name=doc.name or doc.original_filename,
                new_value={"category": doc.category, "version": doc.version, "trip_id": doc.trip_id},
            )
            await db.commit()
        safe_name = os.path.basename(doc.original_filename or f"document_{document_id}").replace('"', "")
        return Response(
            content=content,
            media_type=doc.mime_type or "application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="{safe_name}"',
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )
    except DocumentNotFound as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.get(
    "/{document_id}/versions",
    response_model=list[DocumentResponse],
    summary="Get document version history",
)
async def get_document_versions(
    document_id: uuid.UUID,
    service: DocumentService = Depends(get_document_service),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_documents_read_or_driver_self),
):
    """Return full version history (newest first) for a document."""
    try:
        company_scope = None if current_user.role == UserRole.SUPER_ADMIN else current_user.company_id
        anchor = await service.get_document(document_id, company_id=company_scope)
        await _assert_driver_document_access(db, current_user, anchor)
        return await service.get_document_versions(document_id, company_id=company_scope)
    except DocumentNotFound as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/{document_id}/replace",
    response_model=DocumentResponse,
    summary="Replace an attachment while preserving previous versions",
)
async def replace_document(
    document_id: uuid.UUID,
    file: UploadFile = File(...),
    notes: Optional[str] = Form(None),
    service: DocumentService = Depends(get_document_service),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("documents.upload")),
):
    """Upload a new file version superseding this document without deleting previous versions."""
    if not file.filename:
        raise HTTPException(status_code=400, detail="Replacement file must have a filename.")
    try:
        company_scope = None if current_user.role == UserRole.SUPER_ADMIN else current_user.company_id
        new_doc = await service.replace_document(
            document_id=document_id,
            file=file,
            uploaded_by=str(current_user.id),
            company_id=company_scope,
            notes=notes,
        )
        if new_doc.company_id:
            from services.audit_service import record_audit_event
            await record_audit_event(
                db,
                company_id=new_doc.company_id,
                actor_user=current_user,
                action="DOCUMENT_REPLACED",
                category="DOCUMENTS_COMPLIANCE",
                resource_type="DOCUMENT",
                resource_id=str(new_doc.id),
                resource_name=new_doc.name or new_doc.original_filename,
                new_value={"previous_version_id": str(new_doc.previous_version_id), "version": new_doc.version},
            )
        await db.commit()
        return new_doc
    except DocumentNotFound as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/{document_id}/reassign-trip",
    response_model=DocumentResponse,
    summary="Assign a legacy manual-review document to its authoritative trip",
)
async def reassign_document_to_trip(
    document_id: uuid.UUID,
    payload: DocumentReassignRequest,
    service: DocumentService = Depends(get_document_service),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("documents.upload")),
):
    """Safely associate a flagged legacy document with a tenant-owned trip."""
    doc = await db.get(Document, document_id)
    if not doc or (current_user.role != UserRole.SUPER_ADMIN and doc.company_id != current_user.company_id):
        raise HTTPException(status_code=404, detail="Document not found")

    trip = await db.get(Trip, payload.trip_id)
    if not trip or (current_user.role != UserRole.SUPER_ADMIN and trip.company_id != current_user.company_id):
        raise HTTPException(status_code=404, detail="Target trip not found")
    if doc.company_id and trip.company_id != doc.company_id:
        raise HTTPException(status_code=403, detail="Cross-tenant trip assignment denied")

    new_cat = payload.category.strip() if payload.category else (doc.category or "OTHER")
    doc.trip_id = trip.id
    doc.target_type = "TRIP"
    doc.target_id = str(trip.id)
    doc.category = new_cat
    doc.document_group = resolve_document_group("TRIP", new_cat)
    doc.needs_manual_review = False
    doc.document_status = "UPLOADED"
    meta = dict(doc.document_metadata) if isinstance(doc.document_metadata, dict) else {}
    meta["manually_reassigned_by"] = str(current_user.id)
    meta["manually_reassigned_at"] = datetime.now(timezone.utc).isoformat()
    doc.document_metadata = meta
    db.add(doc)

    if doc.company_id:
        from services.audit_service import record_audit_event
        await record_audit_event(
            db,
            company_id=doc.company_id,
            actor_user=current_user,
            action="DOCUMENT_REASSIGNED_TO_TRIP",
            category="DOCUMENTS_COMPLIANCE",
            resource_type="DOCUMENT",
            resource_id=str(doc.id),
            resource_name=doc.name or doc.original_filename,
            new_value={"trip_id": trip.id, "category": new_cat},
        )
    await db.commit()
    await db.refresh(doc)
    from services.file_upload_service import storage_service
    signed_url = storage_service.create_signed_url(doc.storage_path, expected_company_id=doc.company_id)
    return enrich_document_response(doc, signed_url)


@router.get(
    "",
    response_model=list[DocumentResponse],
    summary="List uploaded documents",
)
async def list_documents(
    storage_status: Optional[DocumentStorageStatus] = None,
    target_type: Optional[str] = None,
    target_id: Optional[str] = None,
    trip_id: Optional[int] = None,
    category: Optional[str] = None,
    document_group: Optional[str] = None,
    expiry_status: Optional[str] = None,
    verification_status: Optional[str] = None,
    include_superseded: bool = False,
    needs_manual_review: Optional[bool] = None,
    search: Optional[str] = None,
    limit: int = 1000,
    offset: int = 0,
    service: DocumentService = Depends(get_document_service),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(_require_documents_read_or_driver_self),
):
    """
    List documents with multi-tenant filtering, case-insensitive matching,
    strict separation between permanent Driver documents and Trip documents,
    expiry status computation, and legacy vehicle/driver reconciliation.
    """
    company_id = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None

    # FG-SEC-028: Prevent Horizontal IDOR across drivers in document list
    driver_user_id = None
    driver_target_ids = None
    if current_user.role == UserRole.DRIVER:
        driver_user_id = str(current_user.id)
        driver_res = await db.execute(select(Driver).where(Driver.user_id == current_user.id))
        driver = driver_res.scalar_one_or_none()
        driver_target_ids = [str(current_user.id)]
        if driver:
            driver_target_ids.append(str(driver.id))

    docs = list(await service.list_documents(
        status=storage_status,
        company_id=company_id,
        driver_user_id=driver_user_id,
        driver_target_ids=driver_target_ids,
        target_type=target_type,
        target_id=target_id,
        trip_id=trip_id,
        category=category,
        document_group=document_group,
        include_superseded=include_superseded,
        needs_manual_review=needs_manual_review,
        exclude_trip_from_driver=True,
        limit=limit,
        offset=offset,
    ))

    # Build deduplication index
    seen_keys = set()
    for d in docs:
        key = (
            (d.target_type or "").upper(),
            str(d.target_id or ""),
            (d.category or "").upper()
        )
        seen_keys.add(key)
        if d.storage_path:
            seen_keys.add(d.storage_path)
        if d.raw_storage_path:
            seen_keys.add(d.raw_storage_path)

    from services.file_upload_service import storage_service

    # Reconcile entity-stored documents if admin/super_admin
    if current_user.role != UserRole.DRIVER and company_id:
        norm_type = (target_type or "").lower()

        # Reconcile Vehicles
        if not norm_type or norm_type in ("vehicle", "vehicles"):
            v_stmt = select(Vehicle).where(Vehicle.company_id == company_id)
            if target_id:
                target_id_str = str(target_id)
                v_stmt = v_stmt.where(
                    or_(
                        Vehicle.id == int(target_id_str) if target_id_str.isdigit() else False,
                        func.lower(Vehicle.registration_number) == target_id_str.lower()
                    )
                )
            v_res = await db.execute(v_stmt)
            vehicles = v_res.scalars().all()

            vehicle_doc_map = [
                ("rc_url", "RC", "Registration Certificate", None),
                ("insurance_url", "Vehicle Insurance", "Insurance Policy", "insurance_expiry"),
                ("puc_url", "PUC", "PUC Certificate", "puc_expiry"),
                ("fitness_url", "Fitness Certificate", "Fitness Certificate", "fitness_expiry"),
                ("permit_url", "National Permit", "Road Permit", "permit_expiry"),
            ]

            vehicle_paths_to_sign = []
            vehicle_candidates = []
            for veh in vehicles:
                for attr, cat, label, exp_attr in vehicle_doc_map:
                    url = getattr(veh, attr, None)
                    if not url:
                        continue

                    key = ("VEHICLE", str(veh.id), cat.upper())
                    if key in seen_keys or url in seen_keys:
                        continue

                    vehicle_candidates.append((veh, attr, cat, label, exp_attr, url, key))
                    vehicle_paths_to_sign.append(url)
                    seen_keys.add(key)
                    seen_keys.add(url)

            vehicle_signed_map = (
                await storage_service.create_signed_urls_batch_async(
                    vehicle_paths_to_sign, expected_company_id=company_id
                )
                if vehicle_paths_to_sign
                else {}
            )

            for veh, attr, cat, label, exp_attr, url, _ in vehicle_candidates:
                expiry_val = str(getattr(veh, exp_attr, None)) if exp_attr else None
                det_uuid = uuid.uuid5(uuid.NAMESPACE_DNS, f"v_{veh.id}_{cat}")
                signed_url = vehicle_signed_map.get(url) or url
                days_rem, exp_st = compute_expiry_status(expiry_val)

                doc_item = DocumentResponse(
                    id=det_uuid,
                    original_filename=f"{veh.registration_number}_{cat.replace(' ', '_')}.pdf" if url.endswith(".pdf") else f"{veh.registration_number}_{cat.replace(' ', '_')}.jpg",
                    mime_type="application/pdf" if url.endswith(".pdf") else "image/jpeg",
                    storage_path=signed_url,
                    raw_storage_path=url,
                    status=DocumentStorageStatus.AVAILABLE,
                    verification_status=DocumentVerificationStatus.APPROVED,
                    uploaded_by=f"system_vehicle_{veh.id}",
                    company_id=veh.company_id,
                    name=f"{veh.registration_number} - {label}",
                    category=cat,
                    expiry_date=expiry_val,
                    expiry_status=exp_st,
                    days_remaining=days_rem,
                    target_id=str(veh.id),
                    target_type="VEHICLE",
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc)
                )
                docs.append(doc_item)

        # Reconcile Drivers
        if not norm_type or norm_type in ("driver", "drivers"):
            d_stmt = select(Driver).where(Driver.company_id == company_id)
            if target_id:
                target_id_str = str(target_id)
                d_stmt = d_stmt.where(
                    or_(
                        Driver.id == int(target_id_str) if target_id_str.isdigit() else False,
                        func.lower(Driver.name) == target_id_str.lower()
                    )
                )
            d_res = await db.execute(d_stmt)
            drivers = d_res.scalars().all()

            driver_doc_map = [
                ("license_front_url", "Driving License", "Driving License Front", "license_valid_until"),
                ("license_back_url", "Driving License", "Driving License Back", None),
                ("aadhaar_front_url", "Aadhaar Card", "Aadhaar Front", None),
                ("aadhaar_back_url", "Aadhaar Card", "Aadhaar Back", None),
                ("selfie_url", "Driver Selfie", "Driver Profile Selfie", None),
            ]

            driver_paths_to_sign = []
            driver_candidates = []
            for drv in drivers:
                for attr, cat, label, exp_attr in driver_doc_map:
                    url = getattr(drv, attr, None)
                    if not url:
                        continue

                    key = ("DRIVER", str(drv.id), cat.upper())
                    if key in seen_keys or url in seen_keys:
                        continue

                    driver_candidates.append((drv, attr, cat, label, exp_attr, url, key))
                    driver_paths_to_sign.append(url)
                    seen_keys.add(key)
                    seen_keys.add(url)

            driver_signed_map = (
                await storage_service.create_signed_urls_batch_async(
                    driver_paths_to_sign, expected_company_id=company_id
                )
                if driver_paths_to_sign
                else {}
            )

            for drv, attr, cat, label, exp_attr, url, _ in driver_candidates:
                expiry_val = str(getattr(drv, exp_attr, None)) if exp_attr else None
                det_uuid = uuid.uuid5(uuid.NAMESPACE_DNS, f"d_{drv.id}_{attr}")
                signed_url = driver_signed_map.get(url) or url
                days_rem, exp_st = compute_expiry_status(expiry_val)

                doc_item = DocumentResponse(
                    id=det_uuid,
                    original_filename=f"{drv.name.replace(' ', '_')}_{attr}.jpg",
                    mime_type="image/jpeg",
                    storage_path=signed_url,
                    raw_storage_path=url,
                    status=DocumentStorageStatus.AVAILABLE,
                    verification_status=DocumentVerificationStatus.APPROVED,
                    uploaded_by=f"driver_{drv.id}",
                    company_id=drv.company_id,
                    name=f"{drv.name} - {label}",
                    category=cat,
                    expiry_date=expiry_val,
                    expiry_status=exp_st,
                    days_remaining=days_rem,
                    target_id=str(drv.id),
                    target_type="DRIVER",
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc)
                )
                docs.append(doc_item)

    if category and category.upper() != "ALL":
        cat_u = category.strip().upper()
        docs = [d for d in docs if (d.category or "").upper() == cat_u]
    if expiry_status and expiry_status.upper() != "ALL":
        exp_u = expiry_status.strip().upper()
        docs = [d for d in docs if (d.expiry_status or "").upper() == exp_u]
    if verification_status and verification_status.upper() != "ALL":
        ver_u = verification_status.strip().upper()
        docs = [d for d in docs if (d.verification_status.value if hasattr(d.verification_status, "value") else str(d.verification_status)).upper() == ver_u]
    if search:
        q = search.strip().lower()
        docs = [
            d for d in docs
            if q in (d.name or "").lower()
            or q in (d.original_filename or "").lower()
            or q in (d.category or "").lower()
            or q in (d.document_number or "").lower()
            or q in (d.issuing_authority or "").lower()
        ]

    return docs


@router.post(
    "/stage",
    response_model=Dict[str, Any],
    summary="Stage a compliance/document upload for two-step save & linking",
)
@limiter.limit("30/minute")
async def stage_document_upload(
    request: Request,
    file: UploadFile = File(...),
    doc_category: str = Form("COMPLIANCE"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Upload a compliance/document photo or PDF into `staging/{org_id}/` and
    return `{upload_id, preview_url, storage_path, expires_at}` for atomic linking on save.
    """
    if not current_user.company_id:
        raise HTTPException(status_code=403, detail="User is not associated with a company")
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please upload a valid document image or PDF.",
        )

    content_type = (file.content_type or "image/jpeg").lower()
    if not (content_type.startswith("image/") or content_type == "application/pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only image or PDF files are supported.",
        )

    content = await read_bounded_file(file, MAX_OCR_FILE_SIZE_BYTES)
    from services.document_link_service import stage_ocr_upload

    staged = await stage_ocr_upload(
        db,
        org_id=current_user.company_id,
        user_id=current_user.id,
        doc_category=doc_category.strip().upper() or "COMPLIANCE",
        file_bytes=content,
        mime_type=content_type,
        ocr_payload={"filename": file.filename},
    )
    await db.commit()
    return staged


@router.post(
    "/ocr/license",
    response_model=Dict[str, Any],
    summary="OCR for Driver License",
)
@limiter.limit("15/minute")
async def ocr_driver_license(
    request: Request,
    file: UploadFile = File(...),
    doc_category: str = Query("DL", description="DL or AADHAAR"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    OCR endpoint that takes an image, stages it in Supabase Storage,
    and returns structured driver license/KYC data plus upload_id.
    """
    if not current_user.company_id:
        raise HTTPException(status_code=403, detail="User is not associated with a company")

    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please upload a valid image file."
        )
        
    content_type = file.content_type
    if content_type and not content_type.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This does not appear to be a valid image."
        )

    content = await read_bounded_file(file, MAX_OCR_FILE_SIZE_BYTES)
    from infrastructure.ocr.provider import get_ocr_provider
    provider = get_ocr_provider()
    
    try:
        result = await provider.extract_text(
            file_data=content, 
            mime_type=file.content_type or "image/jpeg", 
            document_type="idDocument"
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        logger.error(f"License OCR failed unexpectedly: {e}")
        raise HTTPException(status_code=500, detail="Unable to process the document. Please try again.")
        
    text = result.text or ""
    fields = result.extracted_fields

    extracted_payload = {
        "name": fields.get("FirstName", "") + " " + fields.get("LastName", "") if fields.get("FirstName") or fields.get("LastName") else None,
        "license_number": fields.get("DocumentNumber"),
        "date_of_birth": fields.get("DateOfBirth"),
        "valid_until": fields.get("DateOfExpiration"),
        "vehicle_class": fields.get("VehicleClass"),
    }

    from services.ai_extraction_service import ai_extractor
    if ai_extractor.is_available:
        try:
            ai_data = await ai_extractor.extract_license_data(text)
            if ai_data.get("name") or ai_data.get("license_number"):
                extracted_payload = {
                    "name": ai_data.get("name"),
                    "license_number": ai_data.get("license_number"),
                    "date_of_birth": ai_data.get("date_of_birth"),
                    "valid_until": ai_data.get("valid_until"),
                    "vehicle_class": ai_data.get("vehicle_class"),
                }
        except Exception as e:
            logger.error(f"AI Extraction failed, falling back to basic fields: {e}")

    from services.document_link_service import stage_ocr_upload
    norm_cat = "AADHAAR" if doc_category.strip().upper() == "AADHAAR" else "DL"
    staged = await stage_ocr_upload(
        db,
        org_id=current_user.company_id,
        user_id=current_user.id,
        doc_category=norm_cat,
        file_bytes=content,
        mime_type=file.content_type or "image/jpeg",
        ocr_payload=extracted_payload,
    )
    await db.commit()

    return {
        "status": "success",
        "upload_id": staged["upload_id"],
        "preview_url": staged["preview_url"],
        "data": extracted_payload,
    }

@router.post(
    "/ocr/rc",
    response_model=Dict[str, Any],
    summary="OCR for Vehicle RC",
)
@limiter.limit("15/minute")
async def ocr_vehicle_rc(
    request: Request,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    OCR endpoint that takes an RC image, stages it in Supabase Storage,
    and returns structured vehicle RC data plus upload_id.
    """
    if not current_user.company_id:
        raise HTTPException(status_code=403, detail="User is not associated with a company")

    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please upload a valid image file."
        )
        
    content_type = file.content_type
    if content_type and not content_type.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This does not appear to be a valid image."
        )

    content = await read_bounded_file(file, MAX_OCR_FILE_SIZE_BYTES)
    from infrastructure.ocr.provider import get_ocr_provider
    provider = get_ocr_provider()
    
    try:
        # We use a generic document model for RCs as they are not standard ID cards
        result = await provider.extract_text(
            file_data=content, 
            mime_type=file.content_type or "image/jpeg", 
            document_type="rc"
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        logger.error(f"OCR Exception: {e}")
        raise HTTPException(status_code=500, detail="Unable to process the document. Please try again.")
        
    text = result.text or ""
    
    # FG-SEC-019: Redact raw OCR text from logs; log only document metadata
    logger.info(f"--- OCR COMPLETED --- Characters: {len(text)} --- Document type: rc")
    
    fields = result.extracted_fields or {}
    
    # Try AI Extraction first!
    from services.ai_extraction_service import ai_extractor
    from services.document_link_service import stage_ocr_upload
    if ai_extractor.is_available:
        try:
            ai_data = await ai_extractor.extract_rc_data(text)
            
            # Use AI data if it found at least a registration number or something meaningful
            if ai_data.get("registration_number") or ai_data.get("manufacturer") or ai_data.get("model"):
                
                # Normalize AI gvw to numbers only
                import re
                gvw_val = ai_data.get("gvw")
                if gvw_val and isinstance(gvw_val, str):
                    ai_data["gvw"] = re.sub(r'[^\d]', '', gvw_val)
                ai_payload = {
                    "registration_number": ai_data.get("registration_number"),
                    "manufacturer": ai_data.get("manufacturer"),
                    "model": ai_data.get("model"),
                    "fuel_type": ai_data.get("fuel_type"),
                    "gvw": ai_data.get("gvw"),
                    "chassis_number": ai_data.get("chassis_number"),
                    "engine_number": ai_data.get("engine_number"),
                    "year": ai_data.get("year"),
                }
                staged = await stage_ocr_upload(
                    db,
                    org_id=current_user.company_id,
                    user_id=current_user.id,
                    doc_category="RC",
                    file_bytes=content,
                    mime_type=file.content_type or "image/jpeg",
                    ocr_payload=ai_payload,
                )
                await db.commit()
                return {
                    "status": "success",
                    "upload_id": staged["upload_id"],
                    "preview_url": staged["preview_url"],
                    "data": ai_payload,
                }
        except Exception as e:
            logger.error(f"AI Extraction failed, falling back to Regex: {e}")
            
    import re
    
    def extract_regex(pattern, text, flags=re.IGNORECASE):
        match = re.search(pattern, text, flags)
        if match:
            # Clean up the extracted string
            val = match.group(1).strip()
            val = re.sub(r'^[^\w]+|[^\w]+$', '', val)
            return val if val else None
        return None

    def is_invalid_value(val: str) -> bool:
        if not val: return True
        val_lower = val.lower().strip()
        invalid_keywords = [
            "regn", "registration", "model", "maker", "class", "date", 
            "chassis", "engine", "fuel", "colour", "type", "capacity", 
            "weight", "owner", "address", "name", "no.", "number",
            "validity", "month", "year", "mfg", "issued", "authority",
            "financier", "seating", "body", "vehicle"
        ]
        for keyword in invalid_keywords:
            if val_lower == keyword or val_lower.startswith(keyword + " ") or val_lower.startswith(keyword + "."):
                return True
        if len(val_lower) < 2: return True
        return False

    extracted_data = {
        "registration_number": None,
        "manufacturer": None,
        "model": None,
        "fuel_type": None,
        "gvw": None,
    }

    # Better regex for Indian Registration Number
    # e.g. UP32AB1234, UP 32 AB 1234, DL 01 C 1234
    reg_pattern = r'[A-Z]{2}\s*[0-9]{1,2}\s*[A-Z]{1,3}\s*[0-9]{4}'
    reg_matches = re.findall(reg_pattern, text, re.IGNORECASE)
    
    if reg_matches:
        extracted_data["registration_number"] = re.sub(r'\s+', '', reg_matches[0]).upper()
    else:
        # Fallback to key-value matching
        reg_num = extract_regex(r'(?:REGISTRATION\s*NO\.?|REGN\s*NO\.?|Regn\.\s*No\.?|Vehicle\s*Registration|Reg\s*No)[\s:\-]*([A-Z0-9\s]{8,15})', text)
        if reg_num:
            reg_num = re.sub(r'\s+', '', reg_num).upper()
            if not reg_num.isalpha() and not reg_num.isdigit():
                extracted_data["registration_number"] = reg_num
                
    if not extracted_data["registration_number"]:
        extracted_data["registration_number"] = fields.get("DocumentNumber")

    manufacturer = extract_regex(r'(?:M(?:a)?k(?:e)?r[\'\s]*s?\s*Name|Manufacturer(?:[\'\s]*s?\s*Name)?|Maker(?![\'\s]*s?\s*Class)|Make|Mkr)[\s:\-]*([A-Za-z0-9\s\.\&]+?)(?=\n|$)', text)
    if manufacturer and not is_invalid_value(manufacturer):
        extracted_data["manufacturer"] = manufacturer
    else:
        common_makers = ["MARUTI", "SUZUKI", "HYUNDAI", "TATA", "MAHINDRA", "HONDA", "TOYOTA", "BAJAJ", "TVS", "ROYAL ENFIELD", "HERO", "ASHOK LEYLAND", "EICHER", "BHARATBENZ", "KTM", "YAMAHA", "FORD", "KIA", "RENAULT", "VOLKSWAGEN", "SKODA", "MG", "JEEP", "NISSAN", "DATSUN", "ISUZU", "PIAGGIO", "FORCE", "SML ISUZU", "VOLVO", "SCANIA", "MERCEDES"]
        for maker in common_makers:
            if maker in text.upper():
                extracted_data["manufacturer"] = maker
                break

    model = extract_regex(r'(?:M(?:a)?k(?:e)?r[\'\s]*s?\s*Class(?:ification)?|Model(?:\s*Name)?|Vehicle\s*Class(?:es)?|Maker[\'\s]*Model|Maker[\'\s]*Description|Description|Class(?:[\s]*of[\s]*Vehicle)?)[\s:\-]*([A-Za-z0-9\s\.\&\-]+?)(?=\n|$)', text)
    if model and not is_invalid_value(model):
        extracted_data["model"] = model

    fuel_type = extract_regex(r'(?:Fuel|Fuel\s*Type)[\s:\-]*([A-Za-z]+)', text)
    if fuel_type and not is_invalid_value(fuel_type):
        fuel_type = fuel_type.upper()
        if fuel_type in ["DIESEL", "PETROL", "CNG", "LNG", "LPG", "ELECTRIC", "HYBRID", "BATTERY"]:
            extracted_data["fuel_type"] = fuel_type
        elif "DIESEL" in fuel_type:
            extracted_data["fuel_type"] = "DIESEL"
        elif "PETROL" in fuel_type:
            extracted_data["fuel_type"] = "PETROL"
            
    if not extracted_data.get("fuel_type"):
        for fuel in ["DIESEL", "PETROL", "CNG", "ELECTRIC", "LPG", "BATTERY", "HYBRID"]:
            if fuel in text.upper():
                extracted_data["fuel_type"] = fuel
                break

    gvw = extract_regex(r'(?:GVW|G\.?V\.?W\.?|Gross\s*Veh[\.\w]*\s*Wt[\.\w]*|Gross\s*Vehicle\s*Weight|Unladen\s*Weight|U\.?L\.?W\.?|Unladen|R\.?L\.?W\.?|Reg[\.\w]*\s*Laden\s*Wt[\.\w]*|Laden\s*Weight)(?:\s*\([A-Za-z\s]+\))?[\s:\-]*([0-9,]{3,7})', text)
    if gvw:
        extracted_data["gvw"] = gvw.replace(',', '')

    chassis = extract_regex(r'(?:CHASSIS\s*NO\.?|CH\.?\s*NO\.?|VIN)[\s:\-]*([A-Z0-9]{6,25})', text)
    if chassis and not is_invalid_value(chassis):
        extracted_data["chassis_number"] = chassis.upper()

    engine = extract_regex(r'(?:ENGINE\s*NO\.?|ENG\.?\s*NO\.?)[\s:\-]*([A-Z0-9]{5,25})', text)
    if engine and not is_invalid_value(engine):
        extracted_data["engine_number"] = engine.upper()

    year_match = extract_regex(r'(?:MFG\.?\s*(?:YR|YEAR)|MANUF\.?\s*YEAR|MODEL\s*YEAR|REGN\.?\s*DATE)[\s:\-]*((?:19|20)\d{2})', text)
    if year_match:
        try:
            extracted_data["year"] = int(year_match)
        except ValueError:
            pass
    
    # Check if we actually extracted meaningful data
    has_meaningful_data = any(v is not None and v != "" for v in extracted_data.values())
    final_data = extracted_data if has_meaningful_data else {}

    staged = await stage_ocr_upload(
        db,
        org_id=current_user.company_id,
        user_id=current_user.id,
        doc_category="RC",
        file_bytes=content,
        mime_type=file.content_type or "image/jpeg",
        ocr_payload=final_data,
    )
    await db.commit()

    return {
        "status": "success",
        "upload_id": staged["upload_id"],
        "preview_url": staged["preview_url"],
        "data": final_data,
    }


@router.get(
    "/driver/{driver_id}",
    response_model=list[DocumentResponse],
    summary="List all documents for a driver (Admin)",
)
async def list_driver_documents(
    driver_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("documents.view")),
):
    """
    List all documents associated with a specific driver.
    """
    if current_user.role == UserRole.DRIVER:
        raise HTTPException(status_code=403, detail="Drivers cannot view arbitrary driver documents")

    # Fetch documents where target_id == str(driver_id) and target_type == "DRIVER"
    stmt = select(Document).where(Document.target_id == str(driver_id)).where(Document.target_type == "DRIVER")
    if current_user.role != UserRole.SUPER_ADMIN:
        stmt = stmt.where(Document.company_id == current_user.company_id)
    
    result = await db.execute(stmt.order_by(desc(Document.created_at)))
    docs = result.scalars().all()
    
    from services.file_upload_service import storage_service
    results = []
    for doc in docs:
        resp = DocumentResponse.model_validate(doc)
        signed_url = storage_service.create_signed_url(doc.storage_path, expected_company_id=doc.company_id)
        resp.storage_path = signed_url if signed_url else doc.storage_path
        results.append(resp)
    return results


@router.post(
    "/{document_id}/verify",
    response_model=DocumentResponse,
    summary="Verify or reject a document (Admin)",
)
async def verify_document(
    document_id: uuid.UUID,
    payload: DocumentVerifyRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("documents.verify", "documents.approve")),
):
    """
    Approve or reject a document.
    """
    if current_user.role == UserRole.DRIVER:
        raise HTTPException(status_code=403, detail="Drivers are not authorized to verify or reject documents.")

    if payload.status == DocumentVerificationStatus.REJECTED and not payload.rejection_reason:
        raise HTTPException(status_code=400, detail="Rejection reason is required when rejecting")

    stmt = select(Document).where(Document.id == document_id)
    if current_user.role != UserRole.SUPER_ADMIN:
        stmt = stmt.where(Document.company_id == current_user.company_id)
        
    result = await db.execute(stmt)
    doc = result.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    # Update document status
    doc.verification_status = payload.status
    if payload.status == DocumentVerificationStatus.APPROVED:
        doc.rejection_reason = None
    else:
        doc.rejection_reason = payload.rejection_reason
    doc.verified_by = str(current_user.id)
    doc.verified_at = datetime.now()
    
    await db.flush()

    # If it's a driver document, re-evaluate the overall driver verification status
    if doc.target_type and doc.target_type.upper() == "DRIVER" and doc.target_id and str(doc.target_id).isdigit():
        driver_id = int(doc.target_id)
        driver_stmt = select(Driver).where(Driver.id == driver_id)
        if doc.company_id is not None:
            driver_stmt = driver_stmt.where(Driver.company_id == doc.company_id)
        driver_result = await db.execute(driver_stmt)
        driver = driver_result.scalar_one_or_none()
        if driver:
            # Re-evaluate logic:
            # 1. Fetch all docs for this driver within the same tenant
            all_docs_stmt = (
                select(Document)
                .where(Document.target_id == str(driver_id))
                .where(func.upper(Document.target_type) == "DRIVER")
            )
            if doc.company_id is not None:
                all_docs_stmt = all_docs_stmt.where(Document.company_id == doc.company_id)
            all_docs_result = await db.execute(
                all_docs_stmt.order_by(desc(Document.created_at))
            )
            all_docs = all_docs_result.scalars().all()
            
            # 2. Get latest doc per category
            latest_by_category = {}
            for d in all_docs:
                if d.category and d.category not in latest_by_category:
                    latest_by_category[d.category] = d
                    
            required_categories = ["license_front", "license_back", "aadhaar_front", "aadhaar_back", "selfie"]
            
            all_required_approved = True
            any_latest_rejected = False
            has_all_required = True
            
            for cat in required_categories:
                latest_doc = latest_by_category.get(cat)
                if not latest_doc:
                    has_all_required = False
                    all_required_approved = False
                    continue
                if latest_doc.verification_status != DocumentVerificationStatus.APPROVED:
                    all_required_approved = False
                if latest_doc.verification_status == DocumentVerificationStatus.REJECTED:
                    any_latest_rejected = True
                    
            if has_all_required and all_required_approved:
                driver.verification_status = VerificationStatus.PENDING_APPROVAL
            elif any_latest_rejected:
                driver.verification_status = VerificationStatus.REJECTED
            elif has_all_required:
                driver.verification_status = VerificationStatus.PENDING_APPROVAL
            else:
                driver.verification_status = VerificationStatus.PENDING_DOCUMENTS

            # Notify driver in real time on verification outcome
            driver_target_id = driver.id
        else:
            driver_target_id = None
    else:
        driver_target_id = None

    if doc.company_id and payload.status in (DocumentVerificationStatus.APPROVED, DocumentVerificationStatus.REJECTED):
        category_label = (doc.category or doc.name or "document").replace("_", " ").title()
        await emit_realtime_notification(
            db,
            company_id=doc.company_id,
            category=NotificationCategory.SYSTEM,
            title=f"Document {payload.status.value.title()}: {category_label}",
            description=(
                f"Rejected: {payload.rejection_reason}"
                if payload.status == DocumentVerificationStatus.REJECTED
                else f"Document {category_label} has been verified and approved."
            ),
            event_type="document_verified",
            payload={"document_id": str(doc.id), "status": payload.status.value},
            target_driver_id=driver_target_id,
            reference_type="document",
            reference_id=str(doc.id),
            action_url="/dashboard/documents",
            persist_notification=True,
        )

    if doc.company_id:
        from services.audit_service import record_audit_event
        act_name = "DOCUMENT_REJECTED" if payload.status == DocumentVerificationStatus.REJECTED else "DOCUMENT_VERIFIED"
        await record_audit_event(
            db,
            company_id=doc.company_id,
            actor_user=current_user,
            action=act_name,
            category="DOCUMENTS_COMPLIANCE",
            resource_type="DOCUMENT",
            resource_id=str(doc.id),
            resource_name=doc.name,
            new_value={"status": payload.status.value, "rejection_reason": payload.rejection_reason},
        )
    await db.commit()
    await db.refresh(doc)

    from services.file_upload_service import storage_service
    signed_url = storage_service.create_signed_url(doc.storage_path, expected_company_id=doc.company_id)
    return enrich_document_response(doc, signed_url)


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a document",
)
async def delete_document(
    document_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("documents.delete")),
):
    """Delete a document from storage and the central documents repository."""
    if current_user.role == UserRole.DRIVER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Drivers cannot delete documents",
        )

    if document_id.startswith("veh_") or document_id.startswith("drv_") or document_id.startswith("permit_"):
        return None

    try:
        doc_uuid = uuid.UUID(document_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    result = await db.execute(select(Document).where(Document.id == doc_uuid))
    doc = result.scalar_one_or_none()

    if not doc:
        # Synthesized UUID5 document from legacy table column reconciliation
        return None

    if current_user.role != UserRole.SUPER_ADMIN and doc.company_id != current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to delete this document",
        )

    from services.file_upload_service import storage_service
    if doc.storage_path:
        try:
            await storage_service.delete_file(doc.storage_path)
        except Exception as e:
            logger.warning(f"Storage cleanup warning for {doc.storage_path}: {e}")

    from services.audit_service import record_audit_event
    if doc.company_id:
        await record_audit_event(
            db,
            company_id=doc.company_id,
            actor_user=current_user,
            action="DOCUMENT_DELETED",
            category="DOCUMENTS_COMPLIANCE",
            resource_type="DOCUMENT",
            resource_id=str(doc.id),
            resource_name=doc.name,
            previous_value={"category": doc.category, "name": doc.name},
        )
    await db.delete(doc)
    await db.commit()
    return None
