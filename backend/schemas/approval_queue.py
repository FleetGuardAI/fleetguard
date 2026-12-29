"""
FleetGuard — Copilot Approval Queue Pydantic Schemas
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


SubmissionType = Literal["FUEL_RECEIPT", "POD_UPLOAD", "INCIDENT_REPORT", "TRIP_UPDATE"]
ApprovalStatus = Literal["PENDING", "APPROVED", "REJECTED", "EXPIRED"]
SourceChannel = Literal["DRIVER_APP_CAMERA", "DRIVER_APP_VOICE", "WEB_COPILOT"]


class ApprovalQueueItemOut(BaseModel):
    id: str
    company_id: int
    submission_type: SubmissionType
    status: ApprovalStatus
    driver_id: int
    vehicle_id: Optional[int] = None
    trip_id: Optional[int] = None
    source_channel: SourceChannel
    draft_payload: Dict[str, Any] = Field(default_factory=dict)
    attachment_document_id: Optional[str] = None
    attachment_sha256: Optional[str] = None
    bill_number: Optional[str] = None
    audit_flags: List[str] = Field(default_factory=list)
    rupee_impact_inr: int = 0
    explanation: Optional[str] = None
    audit_metadata: Optional[Dict[str, Any]] = None
    gps_lat: Optional[float] = None
    gps_lng: Optional[float] = None
    odometer_km: Optional[int] = None
    odometer_image_url: Optional[str] = None
    odometer_image_sha256: Optional[str] = None
    odometer_ocr_raw: Optional[str] = None
    captured_lat: Optional[float] = None
    captured_lng: Optional[float] = None
    captured_at: Optional[datetime] = None
    idempotency_key: str
    reviewed_by: Optional[int] = None
    reviewed_at: Optional[datetime] = None
    rejection_reason: Optional[str] = None
    committed_entity_type: Optional[str] = None
    committed_entity_id: Optional[str] = None
    committed_event_id: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class ApprovalQueueListResponse(BaseModel):
    items: List[ApprovalQueueItemOut] = Field(default_factory=list)
    total_count: int = 0


class ApproveQueueItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overrides: Optional[Dict[str, Any]] = None


class RejectQueueItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rejection_reason: str = Field(..., min_length=3, max_length=255)


class DriverNudgeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str = Field(default="upload_receipt", min_length=1, max_length=64)
    trip_id: Optional[int] = Field(default=None, ge=1)
    note: Optional[str] = Field(default=None, max_length=255)


class DriverNudgeResponse(BaseModel):
    success: bool = True
    driver_id: int
    company_id: int
    topic: str
    trip_id: Optional[int] = None
    note: Optional[str] = None
