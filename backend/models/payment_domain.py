"""
FleetGuard — Enterprise Payments, Settlements & Financial Domain Models
Provides centralized architecture for:
- Vendors & Vendor KYC
- Authoritative Payment Transactions & Lifecycle
- Payout & Approval Requests Workflow
- Driver Advances & Settlement Tracking
- Proof of Payment (PoP) & Verification Documents
- Bank & Provider Statement Reconciliation
- Balanced Double-Entry Financial Ledger
"""

import enum
import uuid
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any, TYPE_CHECKING

from sqlalchemy import (
    Integer, String, Float, Numeric, Boolean, DateTime, Text,
    ForeignKey, Enum, Index, CheckConstraint, func
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base
from utils.encryption import EncryptedString

if TYPE_CHECKING:
    from models.company import Company
    from models.driver_domain import Driver
    from models.vehicle_domain import Vehicle
    from models.trip_domain import Trip
    from models.expense_domain import Expense


# ─── ENUMS ───────────────────────────────────────────────────────────

class VendorCategory(str, enum.Enum):
    FUEL_STATION = "FUEL_STATION"
    WORKSHOP = "WORKSHOP"
    SPARE_PARTS = "SPARE_PARTS"
    TYRE_SUPPLIER = "TYRE_SUPPLIER"
    TOWING = "TOWING"
    TOLL_FASTAG = "TOLL_FASTAG"
    INSURANCE = "INSURANCE"
    LOGISTICS_PARTNER = "LOGISTICS_PARTNER"
    OTHER = "OTHER"

    @classmethod
    def normalize(cls, val: Optional[str]) -> "VendorCategory":
        if not val:
            return cls.OTHER
        cleaned = str(val).strip().upper().replace(" ", "_").replace("-", "_")
        aliases = {
            "FUEL": cls.FUEL_STATION,
            "PETROL_PUMP": cls.FUEL_STATION,
            "MECHANIC": cls.WORKSHOP,
            "GARAGE": cls.WORKSHOP,
            "REPAIR": cls.WORKSHOP,
            "TYRE": cls.TYRE_SUPPLIER,
            "TIRE": cls.TYRE_SUPPLIER,
            "PARTS": cls.SPARE_PARTS,
            "FASTAG": cls.TOLL_FASTAG,
            "TOLL": cls.TOLL_FASTAG,
        }
        if cleaned in aliases:
            return aliases[cleaned]
        for member in cls:
            if member.value == cleaned:
                return member
        return cls.OTHER


class VendorKycStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    PENDING_VERIFICATION = "PENDING_VERIFICATION"
    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"
    SUSPENDED = "SUSPENDED"


class PaymentTransactionType(str, enum.Enum):
    DRIVER_ADVANCE = "DRIVER_ADVANCE"
    DRIVER_SETTLEMENT = "DRIVER_SETTLEMENT"
    VENDOR_SETTLEMENT = "VENDOR_SETTLEMENT"
    EXPENSE_REIMBURSEMENT = "EXPENSE_REIMBURSEMENT"
    FUEL_PAYMENT = "FUEL_PAYMENT"
    MAINTENANCE_PAYMENT = "MAINTENANCE_PAYMENT"
    TOLL_PAYMENT = "TOLL_PAYMENT"
    TRIP_PAYMENT = "TRIP_PAYMENT"
    CUSTOMER_RECEIPT = "CUSTOMER_RECEIPT"
    OTHER_PAYMENT = "OTHER_PAYMENT"

    @classmethod
    def normalize(cls, val: Optional[str]) -> "PaymentTransactionType":
        if not val:
            return cls.OTHER_PAYMENT
        cleaned = str(val).strip().upper().replace(" ", "_").replace("-", "_")
        for member in cls:
            if member.value == cleaned:
                return member
        return cls.OTHER_PAYMENT


class RecipientType(str, enum.Enum):
    DRIVER = "DRIVER"
    VENDOR = "VENDOR"
    EMPLOYEE = "EMPLOYEE"
    OTHER = "OTHER"


class PaymentMethod(str, enum.Enum):
    UPI = "UPI"
    NEFT = "NEFT"
    IMPS = "IMPS"
    RTGS = "RTGS"
    BANK_TRANSFER = "BANK_TRANSFER"
    CASH = "CASH"
    CHEQUE = "CHEQUE"
    PAYMENT_GATEWAY = "PAYMENT_GATEWAY"

    @classmethod
    def requires_proof(cls, method: Optional[str]) -> bool:
        """Mandatory Proof of Payment requirements per FinTech audit rules."""
        if not method:
            return True
        m = str(method).strip().upper()
        # Cash is explicitly OPTIONAL; all electronic/bank/cheque methods are MANDATORY
        if m in ("CASH",):
            return False
        return True


class PaymentLifecycleStatus(str, enum.Enum):
    CREATED = "CREATED"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    REVERSED = "REVERSED"


class ReconciliationStatus(str, enum.Enum):
    UNRECONCILED = "UNRECONCILED"
    MATCHED = "MATCHED"
    DISCREPANCY = "DISCREPANCY"
    MANUALLY_RECONCILED = "MANUALLY_RECONCILED"


class ProofVerificationStatus(str, enum.Enum):
    NOT_REQUIRED = "NOT_REQUIRED"
    PENDING_UPLOAD = "PENDING_UPLOAD"
    UPLOADED = "UPLOADED"
    PENDING_VERIFICATION = "PENDING_VERIFICATION"
    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"


class AdvancePurpose(str, enum.Enum):
    TRIP_EXPENSES = "TRIP_EXPENSES"
    FUEL = "FUEL"
    FOOD_ALLOWANCE = "FOOD_ALLOWANCE"
    TOLL = "TOLL"
    EMERGENCY = "EMERGENCY"
    OTHER = "OTHER"


class AdvanceStatus(str, enum.Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    DISBURSED = "DISBURSED"
    PARTIALLY_SETTLED = "PARTIALLY_SETTLED"
    SETTLED = "SETTLED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


# ─── MODELS ──────────────────────────────────────────────────────────

class Vendor(Base):
    """
    Fleet supplier, workshop, fuel pump, or parts vendor record.
    """
    __tablename__ = "vendors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    business_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True,
        default=lambda: f"ven_{uuid.uuid4().hex[:12]}"
    )
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )

    legal_name: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[VendorCategory] = mapped_column(
        Enum(VendorCategory, native_enum=False, length=50), nullable=False, default=VendorCategory.OTHER, index=True
    )

    contact_person: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    mobile_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)
    email: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)

    business_address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    city: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    state: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    pincode: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    gstin: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)
    pan: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)

    bank_account_holder: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    bank_account_number: Mapped[Optional[str]] = mapped_column(EncryptedString(255), nullable=True)
    bank_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    bank_ifsc: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    upi_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    kyc_status: Mapped[VendorKycStatus] = mapped_column(
        Enum(VendorKycStatus, native_enum=False, length=50), nullable=False, default=VendorKycStatus.DRAFT, index=True
    )
    kyc_verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    kyc_verified_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    kyc_rejection_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    kyc_documents: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True, default=dict)

    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    def mask_bank_account(self) -> str:
        """Return masked account for safe ordinary presentation."""
        acc = self.bank_account_number
        if not acc or str(acc).startswith("enc:v1:") or len(str(acc)) < 4:
            return "••••"
        return f"••••{str(acc)[-4:]}"


class PaymentTransaction(Base):
    """
    Authoritative single-source ledger record of financial payouts, advances, and settlements.
    """
    __tablename__ = "payment_transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    business_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True,
        default=lambda: f"txn_{uuid.uuid4().hex[:12]}"
    )
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )

    transaction_type: Mapped[PaymentTransactionType] = mapped_column(
        Enum(PaymentTransactionType, native_enum=False, length=50), nullable=False, index=True
    )

    recipient_type: Mapped[RecipientType] = mapped_column(
        Enum(RecipientType, native_enum=False, length=50), nullable=False, index=True
    )
    recipient_name: Mapped[str] = mapped_column(String(200), nullable=False)
    recipient_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    driver_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("drivers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    vendor_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("vendors.id", ondelete="SET NULL"), nullable=True, index=True
    )
    vehicle_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("vehicles.id", ondelete="SET NULL"), nullable=True, index=True
    )
    trip_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("trips.id", ondelete="SET NULL"), nullable=True, index=True
    )
    expense_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("expenses.id", ondelete="SET NULL"), nullable=True, index=True
    )
    advance_id: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, index=True
    )
    payout_request_id: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, index=True
    )

    # Financial breakdown (strict 2 decimal precision)
    gross_amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False)
    deductions: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False, default=0.00)
    adjustments: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False, default=0.00)
    net_amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="INR")

    payment_method: Mapped[PaymentMethod] = mapped_column(
        Enum(PaymentMethod, native_enum=False, length=50), nullable=False, default=PaymentMethod.UPI
    )
    payment_reference: Mapped[Optional[str]] = mapped_column(String(200), nullable=True, index=True)
    method_details: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True, default=dict)

    status: Mapped[PaymentLifecycleStatus] = mapped_column(
        Enum(PaymentLifecycleStatus, native_enum=False, length=50),
        nullable=False, default=PaymentLifecycleStatus.CREATED, index=True
    )
    reconciliation_status: Mapped[ReconciliationStatus] = mapped_column(
        Enum(ReconciliationStatus, native_enum=False, length=50),
        nullable=False, default=ReconciliationStatus.UNRECONCILED, index=True
    )
    proof_status: Mapped[ProofVerificationStatus] = mapped_column(
        Enum(ProofVerificationStatus, native_enum=False, length=50),
        nullable=False, default=ProofVerificationStatus.PENDING_UPLOAD, index=True
    )

    transaction_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), index=True
    )
    initiated_by: Mapped[str] = mapped_column(String(100), nullable=False)
    approved_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    executed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    failure_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    remarks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    vendor: Mapped[Optional["Vendor"]] = relationship("Vendor", lazy="selectin")
    proofs: Mapped[List["PaymentProofDocument"]] = relationship("PaymentProofDocument", back_populates="transaction", lazy="selectin")


class PayoutRequest(Base):
    """
    Centralized Approval Queue for payments (Advances, Settlements, Reimbursements).
    """
    __tablename__ = "payout_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    business_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True,
        default=lambda: f"req_{uuid.uuid4().hex[:12]}"
    )
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )

    request_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    recipient_type: Mapped[RecipientType] = mapped_column(
        Enum(RecipientType, native_enum=False, length=50), nullable=False
    )
    recipient_name: Mapped[str] = mapped_column(String(200), nullable=False)
    recipient_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    driver_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("drivers.id", ondelete="SET NULL"), nullable=True)
    vendor_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("vendors.id", ondelete="SET NULL"), nullable=True)
    expense_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("expenses.id", ondelete="SET NULL"), nullable=True)
    trip_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("trips.id", ondelete="SET NULL"), nullable=True)
    vehicle_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("vehicles.id", ondelete="SET NULL"), nullable=True)

    amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False)
    proposed_payment_method: Mapped[PaymentMethod] = mapped_column(
        Enum(PaymentMethod, native_enum=False, length=50), nullable=False, default=PaymentMethod.UPI
    )
    priority: Mapped[str] = mapped_column(String(20), nullable=False, default="NORMAL")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="PENDING", index=True)

    requested_by: Mapped[str] = mapped_column(String(100), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    reviewed_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewer_remarks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    rejection_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_transaction_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class DriverAdvance(Base):
    """
    Driver Cash/Fuel Advance lifecycle tracking.
    """
    __tablename__ = "driver_advances"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    business_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True,
        default=lambda: f"adv_{uuid.uuid4().hex[:12]}"
    )
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    driver_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drivers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    vehicle_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("vehicles.id", ondelete="SET NULL"), nullable=True
    )
    trip_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("trips.id", ondelete="SET NULL"), nullable=True
    )

    amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False)
    purpose: Mapped[AdvancePurpose] = mapped_column(
        Enum(AdvancePurpose, native_enum=False, length=50), nullable=False, default=AdvancePurpose.TRIP_EXPENSES
    )

    disbursed_amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False, default=0.00)
    settled_amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False, default=0.00)
    remaining_balance: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False, default=0.00)

    payment_method: Mapped[PaymentMethod] = mapped_column(
        Enum(PaymentMethod, native_enum=False, length=50), nullable=False, default=PaymentMethod.CASH
    )
    payment_reference: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)

    status: Mapped[AdvanceStatus] = mapped_column(
        Enum(AdvanceStatus, native_enum=False, length=50),
        nullable=False, default=AdvanceStatus.PENDING, index=True
    )

    expected_settlement_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    issued_by: Mapped[str] = mapped_column(String(100), nullable=False)
    approved_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    disbursed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    settled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    remarks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class PaymentProofDocument(Base):
    """
    Proof of Payment (PoP) evidence: bank receipts, UPI screenshots, NEFT/RTGS slips, vouchers.
    """
    __tablename__ = "payment_proof_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    transaction_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("payment_transactions.id", ondelete="CASCADE"), nullable=True, index=True
    )
    payout_request_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("payout_requests.id", ondelete="SET NULL"), nullable=True, index=True
    )

    payment_method: Mapped[str] = mapped_column(String(50), nullable=False)
    document_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_url: Mapped[str] = mapped_column(Text, nullable=False)
    storage_reference: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    uploaded_by: Mapped[str] = mapped_column(String(100), nullable=False)
    verification_status: Mapped[ProofVerificationStatus] = mapped_column(
        Enum(ProofVerificationStatus, native_enum=False, length=50),
        nullable=False, default=ProofVerificationStatus.PENDING_VERIFICATION, index=True
    )
    verified_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    verification_remarks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    transaction: Mapped[Optional["PaymentTransaction"]] = relationship("PaymentTransaction", back_populates="proofs")


class ReconciliationRecord(Base):
    """
    Statement transaction record for automated and manual matching against internal ledger.
    """
    __tablename__ = "reconciliation_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    external_reference: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    statement_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False)
    entry_type: Mapped[str] = mapped_column(String(20), nullable=False) # DEBIT or CREDIT
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    matched_transaction_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("payment_transactions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    match_status: Mapped[ReconciliationStatus] = mapped_column(
        Enum(ReconciliationStatus, native_enum=False, length=50),
        nullable=False, default=ReconciliationStatus.UNRECONCILED, index=True
    )
    discrepancy_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reconciled_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    reconciled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FinancialLedgerEntry(Base):
    """
    Double-entry accounting balanced ledger for verified financial transactions.
    """
    __tablename__ = "financial_ledger_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entry_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True,
        default=lambda: f"led_{uuid.uuid4().hex[:12]}"
    )
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    transaction_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("payment_transactions.id", ondelete="SET NULL"), nullable=True, index=True
    )

    account_code: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    account_name: Mapped[str] = mapped_column(String(150), nullable=False)

    debit_amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False, default=0.00)
    credit_amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False, default=0.00)

    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_reversal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reversal_of_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    posted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), index=True
    )
