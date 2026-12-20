from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import List, Optional
from datetime import datetime, timezone

from database import get_db
from models.admin_domain import AdminUser, AdminAuditLog
from models.document import Document, DocumentVerificationStatus, DocumentStorageStatus
from models.notification import Notification, NotificationCategory
from services.admin_auth_service import require_admin_permission
from pydantic import BaseModel, ConfigDict
import uuid

router = APIRouter(prefix="/api/v1/admin/documents", tags=["Admin Documents"])

class DocumentResponse(BaseModel):
    id: uuid.UUID
    original_filename: str
    mime_type: str
    status: DocumentStorageStatus
    verification_status: DocumentVerificationStatus
    uploaded_by: Optional[str] = None
    company_id: Optional[int] = None
    name: Optional[str] = None
    category: Optional[str] = None
    target_type: Optional[str] = None
    target_id: Optional[str] = None
    trip_id: Optional[int] = None
    driver_id: Optional[int] = None
    vehicle_id: Optional[int] = None
    document_group: Optional[str] = None
    version: int = 1
    is_current: bool = True
    is_generated: bool = False
    needs_manual_review: bool = False
    document_status: Optional[str] = None
    rejection_reason: Optional[str] = None
    created_at: datetime
    
    model_config = ConfigDict(from_attributes=True)

class VerificationRequest(BaseModel):
    reason: Optional[str] = None

@router.get("/", response_model=List[DocumentResponse])
async def list_documents(
    target_type: Optional[str] = Query(None),
    needs_manual_review: Optional[bool] = Query(None),
    current_only: bool = Query(True),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    admin: AdminUser = Depends(require_admin_permission("documents.view")),
    db: AsyncSession = Depends(get_db)
):
    from sqlalchemy import func
    from services.document_taxonomy import is_trip_specific_category

    stmt = select(Document).order_by(Document.created_at.desc())
    if current_only:
        stmt = stmt.where(Document.is_current == True)
    if target_type:
        stmt = stmt.where(func.upper(Document.target_type) == target_type.strip().upper())
    if needs_manual_review is not None:
        stmt = stmt.where(Document.needs_manual_review == needs_manual_review)
    result = await db.execute(stmt.limit(limit).offset(offset))
    rows = list(result.scalars().all())
    if (target_type or "").strip().upper() == "DRIVER":
        rows = [d for d in rows if not d.needs_manual_review and not is_trip_specific_category(d.category)]
    return rows

@router.post("/{doc_id}/approve", response_model=DocumentResponse)
async def approve_document(
    doc_id: uuid.UUID,
    admin: AdminUser = Depends(require_admin_permission("documents.verify")),
    db: AsyncSession = Depends(get_db)
):
    doc = await db.get(Document, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
        
    doc.verification_status = DocumentVerificationStatus.APPROVED
    doc.verified_by = str(admin.id)
    doc.verified_at = datetime.now(timezone.utc)
    doc.rejection_reason = None
    
    audit = AdminAuditLog(
        admin_id=admin.id,
        action="DOCUMENT_APPROVED",
        resource_type="Document",
        resource_id=str(doc.id)
    )
    db.add(audit)
    
    if doc.company_id:
        notif = Notification(
            category=NotificationCategory.SYSTEM,
            title="Document Approved",
            description=f"Your document {doc.original_filename} has been approved.",
            company_id=doc.company_id
        )
        db.add(notif)
    
    await db.commit()
    await db.refresh(doc)
    return doc

@router.post("/{doc_id}/reject", response_model=DocumentResponse)
async def reject_document(
    doc_id: uuid.UUID,
    payload: VerificationRequest,
    admin: AdminUser = Depends(require_admin_permission("documents.verify")),
    db: AsyncSession = Depends(get_db)
):
    doc = await db.get(Document, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
        
    doc.verification_status = DocumentVerificationStatus.REJECTED
    doc.verified_by = str(admin.id)
    doc.verified_at = datetime.now(timezone.utc)
    doc.rejection_reason = payload.reason
    
    audit = AdminAuditLog(
        admin_id=admin.id,
        action="DOCUMENT_REJECTED",
        resource_type="Document",
        resource_id=str(doc.id),
        reason=payload.reason
    )
    db.add(audit)
    
    if doc.company_id:
        notif = Notification(
            category=NotificationCategory.SYSTEM,
            title="Document Rejected",
            description=f"Your document {doc.original_filename} was rejected. Reason: {payload.reason}",
            company_id=doc.company_id
        )
        db.add(notif)
    
    await db.commit()
    await db.refresh(doc)
    return doc
