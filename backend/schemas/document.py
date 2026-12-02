"""
FleetGuard — Document Schemas
Pydantic models for Document validation, mandatory expiry enforcement,
category-specific metadata, and expiry monitoring.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
import uuid

from pydantic import BaseModel, ConfigDict, Field

from models.document import DocumentStorageStatus, DocumentVerificationStatus


class DocumentBase(BaseModel):
    """Base fields shared across document schemas."""

    original_filename: str = Field(..., examples=["vehicle_insurance.pdf"])
    mime_type: str = Field(..., examples=["image/jpeg", "application/pdf"])
    uploaded_by: Optional[str] = Field(None, examples=["12"])
    company_id: Optional[int] = Field(None, examples=[1])
    name: Optional[str] = Field(None)
    category: Optional[str] = Field(None)
    expiry_date: Optional[str] = Field(None, description="Expiration date (YYYY-MM-DD).")
    document_number: Optional[str] = Field(None)
    issue_date: Optional[str] = Field(None, description="Issue date (YYYY-MM-DD).")
    issuing_authority: Optional[str] = Field(None)
    is_non_expiring: bool = Field(False)
    non_expiring_justification: Optional[str] = Field(None)
    non_expiring_authorized_by: Optional[str] = Field(None)
    document_metadata: Optional[Dict[str, Any]] = Field(None)
    version: int = Field(1)
    previous_version_id: Optional[uuid.UUID] = Field(None)
    target_id: Optional[str] = Field(None)
    target_type: Optional[str] = Field(None)


class DocumentCreate(DocumentBase):
    """Schema for creating a new Document record."""
    storage_path: str = Field(..., examples=["company_1/documents/abc.pdf"])


class DocumentUpdate(BaseModel):
    """Schema for updating Document storage status, verification, or expiry metadata."""
    status: Optional[DocumentStorageStatus] = None
    verification_status: Optional[DocumentVerificationStatus] = None
    rejection_reason: Optional[str] = None
    verified_by: Optional[str] = None
    verified_at: Optional[datetime] = None
    name: Optional[str] = None
    category: Optional[str] = None
    expiry_date: Optional[str] = None
    document_number: Optional[str] = None
    issue_date: Optional[str] = None
    issuing_authority: Optional[str] = None
    is_non_expiring: Optional[bool] = None
    non_expiring_justification: Optional[str] = None
    non_expiring_authorized_by: Optional[str] = None
    document_metadata: Optional[Dict[str, Any]] = None


class DocumentMetadataPatchRequest(BaseModel):
    """User-facing PATCH payload for updating document details & mandatory expiry."""
    name: Optional[str] = None
    category: Optional[str] = None
    expiry_date: Optional[str] = None
    document_number: Optional[str] = None
    issue_date: Optional[str] = None
    issuing_authority: Optional[str] = None
    is_non_expiring: Optional[bool] = None
    non_expiring_justification: Optional[str] = None
    document_metadata: Optional[Dict[str, Any]] = None


class DocumentResponse(DocumentBase):
    """Schema for returning Document data to clients."""
    id: uuid.UUID
    storage_path: str
    raw_storage_path: Optional[str] = None
    status: DocumentStorageStatus
    verification_status: DocumentVerificationStatus
    rejection_reason: Optional[str] = None
    verified_by: Optional[str] = None
    verified_at: Optional[datetime] = None
    expiry_status: str = "VALID"
    days_remaining: Optional[int] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DocumentVerifyRequest(BaseModel):
    status: DocumentVerificationStatus = Field(..., description="APPROVED or REJECTED")
    rejection_reason: Optional[str] = Field(None, description="Required if status is REJECTED")


class DocumentExpiryConfigUpdate(BaseModel):
    reminder_days: List[int] = Field(default=[30, 15, 7, 1, 0])
    auto_notify_driver: bool = True
    auto_notify_owner: bool = True


class DocumentExpiryConfigResponse(BaseModel):
    company_id: int
    reminder_days: List[int]
    auto_notify_driver: bool
    auto_notify_owner: bool
    updated_by: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# --- Category Schemas & Catalog ---

class CategoryItem(BaseModel):
    code: str
    label: str
    description: Optional[str] = None


class CategoriesResponse(BaseModel):
    entity_type: str
    categories: list[CategoryItem]


DOCUMENT_CATEGORIES_MAP: dict[str, list[dict[str, str]]] = {
    "vehicle": [
        {"code": "RC", "label": "RC (Registration Certificate)", "description": "Vehicle Registration Certificate"},
        {"code": "INSURANCE", "label": "Vehicle Insurance", "description": "Comprehensive or third-party vehicle insurance policy"},
        {"code": "NATIONAL_PERMIT", "label": "National Permit", "description": "All India Tourist / Goods Permit"},
        {"code": "STATE_PERMIT", "label": "State Permit", "description": "State route transport permit"},
        {"code": "FITNESS", "label": "Fitness Certificate", "description": "Vehicle fitness and roadworthiness certificate"},
        {"code": "PUC", "label": "PUC (Pollution Under Control)", "description": "Mandatory emissions test certificate"},
        {"code": "ROAD_TAX", "label": "Road Tax Receipt", "description": "State motor vehicle road tax receipt"},
        {"code": "AUTHORIZATION", "label": "Vehicle Authorization", "description": "Inter-state carrier authorization certificate"},
        {"code": "OTHER", "label": "Other", "description": "Other vehicle compliance documents"},
    ],
    "driver": [
        {"code": "AADHAAR", "label": "Aadhaar Card", "description": "Government-issued Aadhaar identity card (front or back)"},
        {"code": "DRIVING_LICENSE", "label": "Driving License", "description": "Commercial / Heavy transport driving license"},
        {"code": "PAN", "label": "PAN Card", "description": "Income Tax Department Permanent Account Number"},
        {"code": "PASSPORT", "label": "Passport", "description": "Valid Indian or International Passport"},
        {"code": "VOTER_ID", "label": "Voter ID", "description": "Election Commission Voter Identity Card"},
        {"code": "MEDICAL_FITNESS", "label": "Medical Fitness Certificate", "description": "Physician eye checkup & medical fitness certificate"},
        {"code": "POLICE_VERIFICATION", "label": "Police Verification", "description": "Background check and police clearance certificate"},
        {"code": "AGREEMENT", "label": "Driver Agreement", "description": "Employment or contractual driver agreement"},
        {"code": "OTHER", "label": "Other", "description": "Other driver identity or compliance documents"},
    ],
    "permit_entity": [
        {"code": "COMPANY_REG", "label": "Company Registration Certificate", "description": "Certificate of Incorporation / Registration"},
        {"code": "GST", "label": "GST Certificate", "description": "Goods & Services Tax Registration Certificate"},
        {"code": "PAN", "label": "PAN Certificate", "description": "Company / Entity Corporate PAN Card"},
        {"code": "TRANSPORT_LICENSE", "label": "Transport License", "description": "Commercial transport operator license"},
        {"code": "NATIONAL_PERMIT", "label": "National Permit", "description": "Fleet-wide national transit authorization"},
        {"code": "STATE_PERMIT", "label": "State Permit", "description": "State transport authority operations permit"},
        {"code": "TRADE_LICENSE", "label": "Trade License", "description": "Municipal trade and logistics license"},
        {"code": "BUSINESS_AUTH", "label": "Business Authorization", "description": "Regional hub or branch business authorization"},
        {"code": "OTHER", "label": "Other", "description": "Other corporate permits and statutory documents"},
    ]
}


# --- Permit Entity Schemas ---

class PermitEntityBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255, description="Entity or branch name")
    entity_type: str = Field(default="Company", max_length=100, description="Company, Branch, Transport Office, Business Unit, Other")
    registration_number: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = Field(None, max_length=500)
    contact_person: Optional[str] = Field(None, max_length=255)
    contact_number: Optional[str] = Field(None, max_length=50)
    address: Optional[str] = Field(None, max_length=500)
    expiry_date: Optional[str] = Field(None, max_length=50)
    status: str = Field(default="ACTIVE", max_length=50)


class PermitEntityCreate(PermitEntityBase):
    pass


class PermitEntityUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    entity_type: Optional[str] = Field(None, max_length=100)
    registration_number: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = Field(None, max_length=500)
    contact_person: Optional[str] = Field(None, max_length=255)
    contact_number: Optional[str] = Field(None, max_length=50)
    address: Optional[str] = Field(None, max_length=500)
    expiry_date: Optional[str] = Field(None, max_length=50)
    status: Optional[str] = Field(None, max_length=50)


class PermitEntityResponse(PermitEntityBase):
    id: int
    company_id: int
    created_at: datetime
    updated_at: datetime
    document_count: Optional[int] = 0

    model_config = ConfigDict(from_attributes=True)
