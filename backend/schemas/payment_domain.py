"""
FleetGuard — Enterprise Payments & Settlements Domain Schemas
Pydantic schemas for Vendors, Transactions, Approvals, Advances, Proofs & Reconciliation.
"""

from datetime import datetime
from typing import Optional, List, Dict, Any
import re
from pydantic import BaseModel, ConfigDict, Field, field_validator


# ─── VENDOR SCHEMAS ───────────────────────────────────────────────────────────

class VendorCreateRequest(BaseModel):
    legal_name: str
    display_name: str
    category: str = "OTHER"
    contact_person: Optional[str] = None
    mobile_number: Optional[str] = None
    email: Optional[str] = None
    business_address: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    pincode: Optional[str] = None
    gstin: Optional[str] = None
    pan: Optional[str] = None
    bank_account_holder: Optional[str] = None
    bank_account_number: Optional[str] = None
    bank_name: Optional[str] = None
    bank_ifsc: Optional[str] = None
    upi_id: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("mobile_number")
    @classmethod
    def validate_mobile(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        cleaned = re.sub(r"[\s\-]", "", v.strip())
        if not re.match(r"^(\+91)?[6-9]\d{9}$", cleaned):
            raise ValueError("Invalid mobile number. Must be a valid 10-digit Indian phone number.")
        return cleaned

    @field_validator("gstin")
    @classmethod
    def validate_gstin(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        cleaned = v.strip().upper()
        if not re.match(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$", cleaned):
            raise ValueError("Invalid GSTIN format (expected 15 characters, e.g. 07AAAAA0000A1Z5).")
        return cleaned

    @field_validator("pan")
    @classmethod
    def validate_pan(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        cleaned = v.strip().upper()
        if not re.match(r"^[A-Z]{5}[0-9]{4}[A-Z]{1}$", cleaned):
            raise ValueError("Invalid PAN format (expected 10 characters, e.g. ABCDE1234F).")
        return cleaned

    @field_validator("bank_ifsc")
    @classmethod
    def validate_ifsc(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        cleaned = v.strip().upper()
        if not re.match(r"^[A-Z]{4}0[A-Z0-9]{6}$", cleaned):
            raise ValueError("Invalid IFSC code (expected 11 characters with 5th character '0', e.g. SBIN0001234).")
        return cleaned

    @field_validator("bank_account_number")
    @classmethod
    def validate_bank_account(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        cleaned = re.sub(r"[\s\-]", "", v.strip())
        if not re.match(r"^\d{9,18}$", cleaned):
            raise ValueError("Invalid bank account number (must be 9 to 18 numeric digits).")
        return cleaned

    @field_validator("upi_id")
    @classmethod
    def validate_upi(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        cleaned = v.strip().lower()
        if not re.match(r"^[\w.\-]+@[\w.\-]+$", cleaned):
            raise ValueError("Invalid UPI ID format (e.g. merchant@okaxis).")
        return cleaned


class VendorUpdateRequest(BaseModel):
    legal_name: Optional[str] = None
    display_name: Optional[str] = None
    category: Optional[str] = None
    contact_person: Optional[str] = None
    mobile_number: Optional[str] = None
    email: Optional[str] = None
    business_address: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    pincode: Optional[str] = None
    gstin: Optional[str] = None
    pan: Optional[str] = None
    bank_account_holder: Optional[str] = None
    bank_account_number: Optional[str] = None
    bank_name: Optional[str] = None
    bank_ifsc: Optional[str] = None
    upi_id: Optional[str] = None
    notes: Optional[str] = None
    is_active: Optional[bool] = None

    @field_validator("mobile_number")
    @classmethod
    def validate_mobile(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        cleaned = re.sub(r"[\s\-]", "", v.strip())
        if not re.match(r"^(\+91)?[6-9]\d{9}$", cleaned):
            raise ValueError("Invalid mobile number. Must be a valid 10-digit Indian phone number.")
        return cleaned

    @field_validator("gstin")
    @classmethod
    def validate_gstin(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        cleaned = v.strip().upper()
        if not re.match(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$", cleaned):
            raise ValueError("Invalid GSTIN format (expected 15 characters, e.g. 07AAAAA0000A1Z5).")
        return cleaned

    @field_validator("pan")
    @classmethod
    def validate_pan(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        cleaned = v.strip().upper()
        if not re.match(r"^[A-Z]{5}[0-9]{4}[A-Z]{1}$", cleaned):
            raise ValueError("Invalid PAN format (expected 10 characters, e.g. ABCDE1234F).")
        return cleaned

    @field_validator("bank_ifsc")
    @classmethod
    def validate_ifsc(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        cleaned = v.strip().upper()
        if not re.match(r"^[A-Z]{4}0[A-Z0-9]{6}$", cleaned):
            raise ValueError("Invalid IFSC code (expected 11 characters with 5th character '0', e.g. SBIN0001234).")
        return cleaned

    @field_validator("bank_account_number")
    @classmethod
    def validate_bank_account(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        cleaned = re.sub(r"[\s\-]", "", v.strip())
        if not re.match(r"^\d{9,18}$", cleaned):
            raise ValueError("Invalid bank account number (must be 9 to 18 numeric digits).")
        return cleaned

    @field_validator("upi_id")
    @classmethod
    def validate_upi(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        cleaned = v.strip().lower()
        if not re.match(r"^[\w.\-]+@[\w.\-]+$", cleaned):
            raise ValueError("Invalid UPI ID format (e.g. merchant@okaxis).")
        return cleaned


class VendorKycVerifyRequest(BaseModel):
    status: str = "VERIFIED" # VERIFIED, REJECTED, SUSPENDED
    rejection_reason: Optional[str] = None
    notes: Optional[str] = None


class VendorResponse(BaseModel):
    id: int
    business_id: str
    company_id: int
    legal_name: str
    display_name: str
    category: str
    contact_person: Optional[str] = None
    mobile_number: Optional[str] = None
    email: Optional[str] = None
    business_address: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    pincode: Optional[str] = None
    gstin: Optional[str] = None
    pan: Optional[str] = None
    bank_account_holder: Optional[str] = None
    bank_account_masked: Optional[str] = None
    bank_name: Optional[str] = None
    bank_ifsc: Optional[str] = None
    upi_id: Optional[str] = None
    kyc_status: str
    kyc_verified_at: Optional[datetime] = None
    kyc_verified_by: Optional[str] = None
    kyc_rejection_reason: Optional[str] = None
    kyc_documents: Optional[Dict[str, Any]] = None
    notes: Optional[str] = None
    is_active: bool
    total_paid: float = 0.0
    pending_payouts: float = 0.0
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ─── PROOF DOCUMENT SCHEMAS ───────────────────────────────────────────────────

class PaymentProofDocumentResponse(BaseModel):
    id: int
    company_id: int
    transaction_id: Optional[int] = None
    payout_request_id: Optional[int] = None
    payment_method: str
    document_name: str
    file_url: str
    storage_reference: str
    mime_type: str
    file_size_bytes: int
    uploaded_by: str
    verification_status: str
    verified_by: Optional[str] = None
    verified_at: Optional[datetime] = None
    verification_remarks: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ─── TRANSACTION SCHEMAS ──────────────────────────────────────────────────────

class PaymentTransactionCreateRequest(BaseModel):
    transaction_type: str
    recipient_type: str
    recipient_name: str
    recipient_id: Optional[int] = None
    driver_id: Optional[int] = None
    vendor_id: Optional[int] = None
    vehicle_id: Optional[int] = None
    trip_id: Optional[int] = None
    expense_id: Optional[int] = None
    advance_id: Optional[int] = None
    payout_request_id: Optional[int] = None
    gross_amount: float = Field(..., gt=0, description="Must be strictly positive")
    deductions: float = Field(0.0, ge=0)
    adjustments: float = 0.0
    net_amount: Optional[float] = None
    payment_method: str = "UPI"
    payment_reference: Optional[str] = None
    method_details: Optional[Dict[str, Any]] = None
    remarks: Optional[str] = None
    proof_document_url: Optional[str] = None
    proof_document_name: Optional[str] = None


class PaymentTransactionResponse(BaseModel):
    id: int
    business_id: str
    company_id: int
    transaction_type: str
    recipient_type: str
    recipient_name: str
    recipient_id: Optional[int] = None
    driver_id: Optional[int] = None
    vendor_id: Optional[int] = None
    vehicle_id: Optional[int] = None
    trip_id: Optional[int] = None
    expense_id: Optional[int] = None
    advance_id: Optional[int] = None
    payout_request_id: Optional[int] = None

    gross_amount: float = Field(..., gt=0, description="Must be strictly positive")
    deductions: float = Field(0.0, ge=0)
    adjustments: float = 0.0
    net_amount: float
    currency: str = "INR"

    payment_method: str
    payment_reference: Optional[str] = None
    method_details: Optional[Dict[str, Any]] = None

    status: str
    reconciliation_status: str
    proof_status: str

    transaction_date: datetime
    initiated_by: str
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None
    executed_at: Optional[datetime] = None

    failure_reason: Optional[str] = None
    remarks: Optional[str] = None

    # Joined helper labels
    driver_name: Optional[str] = None
    vendor_name: Optional[str] = None
    vehicle_plate: Optional[str] = None
    trip_code: Optional[str] = None

    proof_count: int = 0
    proofs: List[PaymentProofDocumentResponse] = []

    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ─── PAYOUT / APPROVAL REQUEST SCHEMAS ────────────────────────────────────────

class PayoutRequestCreateRequest(BaseModel):
    request_type: str
    recipient_type: str
    recipient_name: str
    recipient_id: Optional[int] = None
    driver_id: Optional[int] = None
    vendor_id: Optional[int] = None
    expense_id: Optional[int] = None
    trip_id: Optional[int] = None
    vehicle_id: Optional[int] = None
    amount: float = Field(..., gt=0, description="Must be strictly positive")
    proposed_payment_method: str = "UPI"
    priority: str = "NORMAL"
    reviewer_remarks: Optional[str] = None


class PayoutApprovalDecisionRequest(BaseModel):
    decision: str # "APPROVE" or "REJECT"
    remarks: Optional[str] = None
    rejection_reason: Optional[str] = None
    payment_method: Optional[str] = None
    payment_reference: Optional[str] = None
    proof_document_url: Optional[str] = None


class PayoutRequestResponse(BaseModel):
    id: int
    business_id: str
    company_id: int
    request_type: str
    recipient_type: str
    recipient_name: str
    recipient_id: Optional[int] = None
    driver_id: Optional[int] = None
    vendor_id: Optional[int] = None
    expense_id: Optional[int] = None
    trip_id: Optional[int] = None
    vehicle_id: Optional[int] = None
    amount: float
    proposed_payment_method: str
    priority: str
    status: str
    requested_by: str
    requested_at: datetime
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    reviewer_remarks: Optional[str] = None
    rejection_reason: Optional[str] = None
    created_transaction_id: Optional[int] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ─── DRIVER ADVANCE SCHEMAS ───────────────────────────────────────────────────

class DriverAdvanceCreateRequest(BaseModel):
    driver_id: int
    vehicle_id: Optional[int] = None
    trip_id: Optional[int] = None
    amount: float = Field(..., gt=0, description="Must be strictly positive")
    purpose: str = "TRIP_EXPENSES"
    payment_method: str = "CASH"
    payment_reference: Optional[str] = None
    expected_settlement_date: Optional[datetime] = None
    remarks: Optional[str] = None


class DriverAdvanceSettleRequest(BaseModel):
    settle_amount: float = Field(..., gt=0, description="Must be strictly positive")
    expense_id: Optional[int] = None
    trip_id: Optional[int] = None
    remarks: Optional[str] = None


class DriverAdvanceResponse(BaseModel):
    id: int
    business_id: str
    company_id: int
    driver_id: int
    driver_name: Optional[str] = None
    driver_phone: Optional[str] = None
    vehicle_id: Optional[int] = None
    vehicle_plate: Optional[str] = None
    trip_id: Optional[int] = None
    amount: float
    purpose: str
    disbursed_amount: float
    settled_amount: float
    remaining_balance: float
    payment_method: str
    payment_reference: Optional[str] = None
    status: str
    expected_settlement_date: Optional[datetime] = None
    issued_by: str
    approved_by: Optional[str] = None
    disbursed_at: Optional[datetime] = None
    settled_at: Optional[datetime] = None
    remarks: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ─── RECONCILIATION SCHEMAS ───────────────────────────────────────────────────

class ReconciliationRecordResponse(BaseModel):
    id: int
    company_id: int
    batch_id: str
    external_reference: str
    statement_date: datetime
    amount: float
    entry_type: str
    description: Optional[str] = None
    matched_transaction_id: Optional[int] = None
    match_status: str
    discrepancy_reason: Optional[str] = None
    reconciled_by: Optional[str] = None
    reconciled_at: Optional[datetime] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ReconciliationImportRequest(BaseModel):
    batch_id: Optional[str] = None
    records: List[Dict[str, Any]]


# ─── ANALYTICS & KPI SCHEMAS ──────────────────────────────────────────────────

class PaymentAnalyticsResponse(BaseModel):
    disbursed_today: float = 0.0
    disbursed_this_month: float = 0.0
    pending_approvals_count: int = 0
    pending_approvals_amount: float = 0.0
    total_outstanding_amount: float = 0.0
    active_advances_amount: float = 0.0
    active_advances_count: int = 0
    verified_vendors_count: int = 0
    total_vendors_count: int = 0
    reconciliation_matched_count: int = 0
    reconciliation_discrepancy_count: int = 0
    method_distribution: Dict[str, float] = {}
    category_distribution: Dict[str, float] = {}
    recent_trends: List[Dict[str, Any]] = []


# ─── PAGINATED RESPONSE WRAPPERS ──────────────────────────────────────────────

class PaginatedPaymentTransactions(BaseModel):
    total: int
    items: List[PaymentTransactionResponse]
    page: int
    limit: int


class PaginatedVendors(BaseModel):
    total: int
    items: List[VendorResponse]
    page: int
    limit: int


class PaginatedPayoutRequests(BaseModel):
    total: int
    items: List[PayoutRequestResponse]
    page: int
    limit: int


class PaginatedDriverAdvances(BaseModel):
    total: int
    items: List[DriverAdvanceResponse]
    page: int
    limit: int
