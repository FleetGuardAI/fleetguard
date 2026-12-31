"""
FleetGuard — Expense Domain Schemas
Pydantic schemas for the Authoritative Expense REST APIs.
"""

from datetime import datetime
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, ConfigDict, Field

from models.expense_domain import ExpenseCategory, ExpenseStatus, PaymentStatus, VerificationStatus


class ExpenseResponse(BaseModel):
    """
    Authoritative read-only representation of an Expense record across all applications.
    """
    id: int
    business_id: str
    
    category: str
    title: Optional[str] = None
    amount: float
    approved_amount: Optional[float] = None
    currency: str = "INR"
    status: str
    payment_status: str = "UNPAID"
    verification_status: str = "UNVERIFIED"
    
    expense_date: datetime
    description: Optional[str] = None
    receipt_reference: Optional[str] = None
    receipt_url: Optional[str] = None
    ocr_data: Optional[Dict[str, Any]] = None
    
    # Linked Entities with joined display labels
    vehicle_id: Optional[int] = None
    vehicle_plate: Optional[str] = None
    driver_id: Optional[int] = None
    driver_name: Optional[str] = None
    trip_id: Optional[int] = None
    maintenance_id: Optional[int] = None
    company_id: Optional[int] = None
    
    # Submitter and Reviewer Tracking
    submitted_by: Optional[str] = None
    origin_type: str = "driver_app"
    origin_id: str = "manual"
    
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    rejection_reason: Optional[str] = None
    reviewer_notes: Optional[str] = None
    
    # Payment Execution
    payment_reference: Optional[str] = None
    paid_at: Optional[datetime] = None
    paid_by: Optional[str] = None
    
    # Category Detail Attributes
    fuel_liters: Optional[float] = None
    fuel_type: Optional[str] = "DIESEL"
    price_per_liter: Optional[float] = None
    fuel_station: Optional[str] = None
    odometer: Optional[float] = None
    expense_metadata: Optional[Dict[str, Any]] = None
    idempotency_key: Optional[str] = Field(None, max_length=128)
    
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ExpenseApproveRequest(BaseModel):
    """Request body for approving an expense."""
    approved_amount: Optional[float] = Field(None, gt=0, description="Optional adjusted approved amount")
    reviewer_notes: Optional[str] = Field(None, max_length=1000, description="Optional approval remarks")


class ExpenseRejectRequest(BaseModel):
    """Request body for rejecting an expense. Rejection reason is mandatory."""
    rejection_reason: str = Field(..., min_length=1, max_length=1000, description="Mandatory reason for rejection")


class ExpenseCorrectionRequest(BaseModel):
    """Request body for requesting driver/submitter correction."""
    correction_notes: str = Field(..., min_length=1, max_length=1000, description="Guidance on required corrections")


class ExpensePaymentRecordRequest(BaseModel):
    """Record payment execution for an approved expense claim."""
    payment_reference: str = Field(..., min_length=1, max_length=255, description="Bank UTR, Fastag tx, or cash voucher reference")
    paid_amount: Optional[float] = Field(None, gt=0, description="Amount disbursed")
    paid_at: Optional[datetime] = Field(None, description="Disbursement timestamp")
    payment_status: Optional[str] = "PAID"


class ExpenseCreateRequest(BaseModel):
    """
    FG-SEC-050: Strict validation enforcing positive amount for new expense records.
    """
    amount: float = Field(..., gt=0, le=10_000_000, description="Expense amount must be strictly positive")
    category: Optional[str] = "MISCELLANEOUS"
    title: Optional[str] = Field(None, max_length=255)
    currency: Optional[str] = "INR"
    description: Optional[str] = Field(None, max_length=2000)
    expense_date: Optional[datetime] = None
    
    vehicle_id: Optional[int] = None
    driver_id: Optional[int] = None
    trip_id: Optional[int] = None
    maintenance_id: Optional[int] = None
    
    # Receipts and OCR
    receipt_reference: Optional[str] = None
    receipt_url: Optional[str] = None
    receipt_staged_upload_id: Optional[str] = None
    staged_upload_id: Optional[str] = None
    ocr_data: Optional[Dict[str, Any]] = None
    
    # Category Specific
    fuel_liters: Optional[float] = None
    fuel_quantity_liters: Optional[float] = None  # Alias for mobile compatibility
    fuel_type: Optional[str] = "DIESEL"
    price_per_liter: Optional[float] = None
    fuel_station: Optional[str] = None
    odometer: Optional[float] = None
    odometer_reading: Optional[float] = None      # Alias for mobile compatibility
    is_full_tank: Optional[bool] = None
    
    expense_metadata: Optional[Dict[str, Any]] = None
    idempotency_key: Optional[str] = Field(None, max_length=128)


class ExpenseUpdateRequest(BaseModel):
    """
    Non-status update payload.
    """
    amount: Optional[float] = Field(None, gt=0, le=10_000_000)
    title: Optional[str] = Field(None, max_length=255)
    category: Optional[str] = None
    description: Optional[str] = Field(None, max_length=2000)
    vehicle_id: Optional[int] = None
    driver_id: Optional[int] = None
    trip_id: Optional[int] = None
    fuel_liters: Optional[float] = None
    fuel_type: Optional[str] = None
    price_per_liter: Optional[float] = None
    fuel_station: Optional[str] = None
    odometer: Optional[float] = None
    receipt_reference: Optional[str] = None
    receipt_url: Optional[str] = None
    expense_metadata: Optional[Dict[str, Any]] = None
    idempotency_key: Optional[str] = Field(None, max_length=128)


class ExpenseCategoryBreakdown(BaseModel):
    category: str
    label: str
    total_amount: float
    percentage: float
    claim_count: int
    avg_amount: float


class ExpenseMonthlyTrend(BaseModel):
    month: str
    claimed_amount: float
    approved_amount: float
    claim_count: int


class ExpenseAnalyticsResponse(BaseModel):
    total_claimed: float = 0.0
    total_pending: float = 0.0
    total_approved: float = 0.0
    total_rejected: float = 0.0
    total_paid: float = 0.0
    total_outstanding_payments: float = 0.0
    total_claims_count: int = 0
    pending_count: int = 0
    approved_count: int = 0
    rejected_count: int = 0
    category_breakdown: List[ExpenseCategoryBreakdown] = []
    monthly_trend: List[ExpenseMonthlyTrend] = []


class ExpenseAuditHistoryItem(BaseModel):
    id: int
    actor: str
    action: str
    previous_status: Optional[str] = None
    new_status: str
    timestamp: datetime
    notes: Optional[str] = None
