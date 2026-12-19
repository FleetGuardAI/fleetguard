"""
FleetGuard — Enterprise Payments & Settlements Domain Router
Authoritative FinTech APIs for:
- Executive Financial KPIs & Telematics Analytics
- Payouts, Vendor Settlements & Authoritative Transactions
- Centralized Approval Queue (Advances, Settlements, Reimbursements)
- Driver Advances Lifecycle & Wallet Settlements
- Vendor Directory & KYC Verification
- Proof of Payment (PoP) Verification & Upload
- Statement Reconciliation & Balanced Double-Entry Ledger
"""

import uuid
import logging
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form, Response, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, or_, desc

from database import get_db
from models.user import User, UserRole
from models.payment_domain import (
    Vendor, VendorCategory, VendorKycStatus,
    PaymentTransaction, PaymentTransactionType, RecipientType, PaymentMethod,
    PaymentLifecycleStatus, ReconciliationStatus, ProofVerificationStatus,
    PayoutRequest, DriverAdvance, AdvanceStatus,
    PaymentProofDocument, ReconciliationRecord, FinancialLedgerEntry
)
from schemas.payment_domain import (
    VendorCreateRequest, VendorUpdateRequest, VendorKycVerifyRequest, VendorResponse, PaginatedVendors,
    PaymentTransactionCreateRequest, PaymentTransactionResponse, PaginatedPaymentTransactions,
    PayoutRequestCreateRequest, PayoutApprovalDecisionRequest, PayoutRequestResponse, PaginatedPayoutRequests,
    DriverAdvanceCreateRequest, DriverAdvanceSettleRequest, DriverAdvanceResponse, PaginatedDriverAdvances,
    PaymentProofDocumentResponse, ReconciliationRecordResponse, ReconciliationImportRequest,
    PaymentAnalyticsResponse
)
from repositories.payment_repository import PaymentRepository, _enum_val
from services.auth_service import require_any_permission, require_permission
from services.subscription_service import require_feature
from services.file_upload_service import storage_service, read_bounded_file

logger = logging.getLogger("fleetguard.payment_domain")

router = APIRouter(
    prefix="/v1/payments",
    tags=["Payments & Financial Management"],
    dependencies=[Depends(require_feature("expense_management"))],
)

FINANCIAL_ROLES = {UserRole.COMPANY_ADMIN, UserRole.SUPER_ADMIN, UserRole.FLEET_MANAGER, UserRole.ACCOUNTANT, UserRole.ADMIN}


def _user_label(user: User, fallback: str = "Manager") -> str:
    return getattr(user, "full_name", None) or getattr(user, "name", None) or getattr(user, "email", fallback)


# ─── 1. ANALYTICS & EXECUTIVE KPIS ───────────────────────────────────────────

def _require_non_driver(user: User) -> User:
    if user.role == UserRole.DRIVER:
        raise HTTPException(status_code=403, detail="Drivers must use driver wallet endpoints for settlement records.")
    return user


@router.get("/analytics", response_model=PaymentAnalyticsResponse)
async def get_payment_analytics(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("payments.view"))
) -> PaymentAnalyticsResponse:
    """
    Retrieve real-time financial metrics: Disbursed today/month, pending approvals,
    active driver advances, verified vendors, reconciliation counts, and payment trends.
    """
    _require_non_driver(current_user)
    repo = PaymentRepository(db)
    cid = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    data = await repo.get_analytics(company_id=cid)
    return PaymentAnalyticsResponse(**data)


# ─── 2. TRANSACTIONS & SETTLEMENTS ───────────────────────────────────────────

@router.get("/transactions", response_model=PaginatedPaymentTransactions)
async def list_transactions(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    transaction_type: Optional[str] = Query(None),
    recipient_type: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    payment_method: Optional[str] = Query(None),
    driver_id: Optional[int] = Query(None),
    vendor_id: Optional[int] = Query(None),
    search: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("payments.view"))
) -> PaginatedPaymentTransactions:
    """Query authoritative transaction ledger with multi-criteria search and pagination."""
    _require_non_driver(current_user)
    repo = PaymentRepository(db)
    cid = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    items, total = await repo.list_transactions(
        company_id=cid,
        page=page,
        limit=limit,
        transaction_type=transaction_type,
        recipient_type=recipient_type,
        status=status,
        payment_method=payment_method,
        driver_id=driver_id,
        vendor_id=vendor_id,
        search=search
    )
    return PaginatedPaymentTransactions(
        total=total,
        items=[PaymentTransactionResponse(**item) for item in items],
        page=page,
        limit=limit
    )


@router.get("/transactions/{transaction_id}", response_model=PaymentTransactionResponse)
async def get_transaction(
    transaction_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("payments.view"))
) -> PaymentTransactionResponse:
    """Fetch single transaction by ID with joined proofs and relations."""
    repo = PaymentRepository(db)
    cid = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    data = await repo.get_transaction_dict(transaction_id=transaction_id, company_id=cid)
    if not data:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return PaymentTransactionResponse(**data)


@router.post("/transactions", response_model=PaymentTransactionResponse, status_code=status.HTTP_201_CREATED)
async def create_transaction(
    payload: PaymentTransactionCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("payments.create"))
) -> PaymentTransactionResponse:
    """Disburse payout / create authoritative transaction record with double-entry ledger entry."""
    cid = current_user.company_id
    if not cid:
        raise HTTPException(status_code=400, detail="User must belong to a company to execute transactions.")

    repo = PaymentRepository(db)
    user_label = _user_label(current_user, "Manager")
    try:
        tx = await repo.create_transaction(company_id=cid, data=payload, initiated_by=user_label)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=cid,
        actor_user=current_user,
        action="PAYMENT_TRANSACTION_CREATED",
        category="FINANCIAL",
        resource_type="PAYMENT",
        resource_id=str(tx.id),
        resource_name=tx.business_id,
        new_value={"net_amount": float(tx.net_amount), "method": str(tx.payment_method.value), "recipient_name": tx.recipient_name},
    )
    await db.commit()

    return PaymentTransactionResponse(
        id=tx.id,
        business_id=tx.business_id,
        company_id=tx.company_id,
        transaction_type=str(tx.transaction_type.value),
        recipient_type=str(tx.recipient_type.value),
        recipient_name=tx.recipient_name,
        recipient_id=tx.recipient_id,
        driver_id=tx.driver_id,
        vendor_id=tx.vendor_id,
        vehicle_id=tx.vehicle_id,
        trip_id=tx.trip_id,
        expense_id=tx.expense_id,
        advance_id=tx.advance_id,
        payout_request_id=tx.payout_request_id,
        gross_amount=float(tx.gross_amount),
        deductions=float(tx.deductions or 0.0),
        adjustments=float(tx.adjustments or 0.0),
        net_amount=float(tx.net_amount),
        currency=tx.currency,
        payment_method=str(tx.payment_method.value),
        payment_reference=tx.payment_reference,
        method_details=tx.method_details or {},
        status=str(tx.status.value),
        reconciliation_status=str(tx.reconciliation_status.value),
        proof_status=str(tx.proof_status.value),
        transaction_date=tx.transaction_date,
        initiated_by=tx.initiated_by,
        approved_by=tx.approved_by,
        approved_at=tx.approved_at,
        executed_at=tx.executed_at,
        failure_reason=tx.failure_reason,
        remarks=tx.remarks,
        proof_count=1 if payload.proof_document_url else 0,
        proofs=[],
        created_at=tx.created_at,
        updated_at=tx.updated_at
    )


@router.post("/transactions/{transaction_id}/proof", response_model=PaymentProofDocumentResponse)
async def upload_transaction_proof(
    transaction_id: int,
    file: Optional[UploadFile] = File(None),
    proof_url: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("payments.create"))
) -> PaymentProofDocumentResponse:
    """Upload Proof of Payment (PoP) file or attach verified URL."""
    _require_non_driver(current_user)
    stmt = select(PaymentTransaction).where(PaymentTransaction.id == transaction_id)
    if current_user.role != UserRole.SUPER_ADMIN:
        stmt = stmt.where(PaymentTransaction.company_id == current_user.company_id)
    tx = (await db.execute(stmt)).scalar_one_or_none()
    if not tx:
        raise HTTPException(status_code=404, detail="Transaction not found")

    if proof_url:
        stripped = proof_url.strip().lower()
        if stripped.startswith(("javascript:", "data:", "vbscript:")):
            raise HTTPException(status_code=400, detail="Unsupported proof URL scheme.")

    file_link = proof_url
    filename = f"proof_txn_{tx.id}_{uuid.uuid4().hex[:6]}"
    mime_type = "application/pdf"
    file_size = 1024

    if file:
        content = await read_bounded_file(file, max_bytes=10 * 1024 * 1024)
        file_size = len(content)
        filename = file.filename or filename
        mime_type = file.content_type or "application/pdf"
        stored_path = await storage_service.upload_bytes(
            data=content,
            folder="payments",
            filename=filename,
            content_type=mime_type,
            company_id=tx.company_id,
        )
        file_link = stored_path

    if not file_link:
        raise HTTPException(status_code=400, detail="Must provide either a file upload or proof_url.")

    user_label = _user_label(current_user, "User")
    proof = PaymentProofDocument(
        company_id=tx.company_id,
        transaction_id=tx.id,
        payout_request_id=tx.payout_request_id,
        payment_method=_enum_val(tx.payment_method),
        document_name=filename,
        file_url=file_link,
        storage_reference=file_link,
        mime_type=mime_type,
        file_size_bytes=file_size,
        uploaded_by=user_label,
        verification_status=ProofVerificationStatus.UPLOADED
    )
    db.add(proof)
    tx.proof_status = ProofVerificationStatus.UPLOADED
    await db.commit()
    await db.refresh(proof)

    return PaymentProofDocumentResponse.model_validate(proof)


# ─── 3. APPROVAL QUEUE & PAYOUT REQUESTS ──────────────────────────────────────

@router.get("/approvals", response_model=PaginatedPayoutRequests)
@router.get("/payouts", response_model=PaginatedPayoutRequests)
async def list_payout_requests(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    status: Optional[str] = Query(None),
    request_type: Optional[str] = Query(None),
    priority: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("payments.view"))
) -> PaginatedPayoutRequests:
    """Fetch pending or historical payout requests in the centralized approval queue."""
    _require_non_driver(current_user)
    repo = PaymentRepository(db)
    cid = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    items, total = await repo.list_payout_requests(
        company_id=cid,
        page=page,
        limit=limit,
        status=status,
        request_type=request_type,
        priority=priority
    )
    return PaginatedPayoutRequests(
        total=total,
        items=[PayoutRequestResponse.model_validate(r) for r in items],
        page=page,
        limit=limit
    )


@router.post("/payouts", response_model=PayoutRequestResponse, status_code=status.HTTP_201_CREATED)
async def create_payout_request(
    payload: PayoutRequestCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("payments.create"))
) -> PayoutRequestResponse:
    """Submit a new payment or settlement request for management review."""
    _require_non_driver(current_user)
    cid = current_user.company_id
    if not cid:
        raise HTTPException(status_code=400, detail="User must belong to a company.")
    repo = PaymentRepository(db)
    user_label = _user_label(current_user, "Staff")
    try:
        req = await repo.create_payout_request(company_id=cid, data=payload, requested_by=user_label)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=cid,
        actor_user=current_user,
        action="PAYOUT_REQUEST_CREATED",
        category="FINANCIAL",
        resource_type="PAYOUT",
        resource_id=str(req.id),
        resource_name=req.recipient_name,
        new_value={"amount": float(req.amount), "request_type": req.request_type},
    )
    await db.commit()
    return PayoutRequestResponse.model_validate(req)


@router.post("/payouts/{payout_id}/review", response_model=PayoutRequestResponse)
async def review_payout_request(
    payout_id: int,
    payload: PayoutApprovalDecisionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("payments.approve", "payments.reject"))
) -> PayoutRequestResponse:
    """Approve or reject a payout request with segregation of duties."""
    repo = PaymentRepository(db)
    cid = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    reviewer_label = _user_label(current_user, "Manager")

    req = await repo.review_payout_request(
        request_id=payout_id,
        decision=payload.decision,
        reviewer=reviewer_label,
        remarks=payload.remarks,
        rejection_reason=payload.rejection_reason,
        payment_method=payload.payment_method,
        payment_reference=payload.payment_reference,
        proof_document_url=payload.proof_document_url,
        company_id=cid
    )
    if not req:
        raise HTTPException(status_code=404, detail="Payout request not found.")
    from services.audit_service import record_audit_event
    dec_up = (payload.decision or "").strip().upper()
    await record_audit_event(
        db,
        company_id=req.company_id,
        actor_user=current_user,
        action="PAYOUT_APPROVED" if "APPROV" in dec_up else "PAYOUT_REJECTED",
        category="FINANCIAL",
        resource_type="PAYOUT",
        resource_id=str(req.id),
        resource_name=req.recipient_name,
        new_value={"decision": dec_up, "amount": float(req.amount), "payment_reference": payload.payment_reference},
    )
    await db.commit()
    return PayoutRequestResponse.model_validate(req)


@router.post("/payouts/{payout_id}/approve", response_model=PayoutRequestResponse)
async def approve_payout_request(
    payout_id: int,
    payment_reference: Optional[str] = Query(None),
    remarks: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("payments.approve"))
) -> PayoutRequestResponse:
    """Shortcut endpoint to approve a payout request."""
    repo = PaymentRepository(db)
    cid = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    reviewer_label = _user_label(current_user, "Manager")

    req = await repo.review_payout_request(
        request_id=payout_id,
        decision="APPROVE",
        reviewer=reviewer_label,
        remarks=remarks,
        payment_reference=payment_reference,
        company_id=cid
    )
    if not req:
        raise HTTPException(status_code=404, detail="Payout request not found.")
    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=req.company_id,
        actor_user=current_user,
        action="PAYOUT_APPROVED",
        category="FINANCIAL",
        resource_type="PAYOUT",
        resource_id=str(req.id),
        resource_name=req.recipient_name,
        new_value={"amount": float(req.amount), "payment_reference": payment_reference},
    )
    await db.commit()
    return PayoutRequestResponse.model_validate(req)


@router.post("/payouts/{payout_id}/reject", response_model=PayoutRequestResponse)
async def reject_payout_request(
    payout_id: int,
    rejection_reason: str = Query("Rejected by manager"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("payments.reject"))
) -> PayoutRequestResponse:
    """Shortcut endpoint to reject a payout request."""
    repo = PaymentRepository(db)
    cid = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    reviewer_label = _user_label(current_user, "Manager")

    req = await repo.review_payout_request(
        request_id=payout_id,
        decision="REJECT",
        reviewer=reviewer_label,
        rejection_reason=rejection_reason,
        company_id=cid
    )
    if not req:
        raise HTTPException(status_code=404, detail="Payout request not found.")
    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=req.company_id,
        actor_user=current_user,
        action="PAYOUT_REJECTED",
        category="FINANCIAL",
        resource_type="PAYOUT",
        resource_id=str(req.id),
        resource_name=req.recipient_name,
        new_value={"rejection_reason": rejection_reason},
    )
    await db.commit()
    return PayoutRequestResponse.model_validate(req)


# ─── 4. DRIVER ADVANCES & SETTLEMENTS ─────────────────────────────────────────

@router.get("/advances", response_model=PaginatedDriverAdvances)
async def list_driver_advances(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    driver_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("payments.view"))
) -> PaginatedDriverAdvances:
    """List driver cash/fuel advances, disbursed amounts, and remaining balances."""
    repo = PaymentRepository(db)
    cid = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    items, total = await repo.list_driver_advances(
        company_id=cid,
        page=page,
        limit=limit,
        driver_id=driver_id,
        status=status
    )
    return PaginatedDriverAdvances(
        total=total,
        items=[DriverAdvanceResponse(**it) for it in items],
        page=page,
        limit=limit
    )


@router.post("/advances", response_model=DriverAdvanceResponse, status_code=status.HTTP_201_CREATED)
async def issue_driver_advance(
    payload: DriverAdvanceCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("payments.create"))
) -> DriverAdvanceResponse:
    """Issue a cash/fuel advance to a driver with automatic ledger and transaction recording."""
    cid = current_user.company_id
    if not cid:
        raise HTTPException(status_code=400, detail="User must belong to a company.")
    repo = PaymentRepository(db)
    user_label = _user_label(current_user, "Manager")
    try:
        adv = await repo.create_driver_advance(company_id=cid, data=payload, issued_by=user_label)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Return formatted advance
    items, _ = await repo.list_driver_advances(company_id=cid, page=1, limit=100, driver_id=adv.driver_id)
    for it in items:
        if it["id"] == adv.id:
            return DriverAdvanceResponse(**it)

    return DriverAdvanceResponse(
        id=adv.id,
        business_id=adv.business_id,
        company_id=adv.company_id,
        driver_id=adv.driver_id,
        amount=float(adv.amount),
        purpose=_enum_val(adv.purpose),
        disbursed_amount=float(adv.disbursed_amount),
        settled_amount=float(adv.settled_amount),
        remaining_balance=float(adv.remaining_balance),
        payment_method=_enum_val(adv.payment_method),
        payment_reference=adv.payment_reference,
        status=_enum_val(adv.status),
        issued_by=adv.issued_by,
        created_at=adv.created_at,
        updated_at=adv.updated_at
    )


@router.post("/advances/{advance_id}/settle", response_model=DriverAdvanceResponse)
async def settle_driver_advance(
    advance_id: int,
    payload: DriverAdvanceSettleRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("payments.create"))
) -> DriverAdvanceResponse:
    """Settle an advance against approved expenses or cash recovery."""
    repo = PaymentRepository(db)
    cid = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    user_label = _user_label(current_user, "Manager")

    try:
        adv = await repo.settle_driver_advance(
            advance_id=advance_id,
            settle_amount=payload.settle_amount,
            settled_by=user_label,
            expense_id=payload.expense_id,
            remarks=payload.remarks,
            company_id=cid
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not adv:
        raise HTTPException(status_code=404, detail="Advance not found.")

    items, _ = await repo.list_driver_advances(company_id=cid, page=1, limit=100, driver_id=adv.driver_id)
    for it in items:
        if it["id"] == adv.id:
            return DriverAdvanceResponse(**it)

    return DriverAdvanceResponse(
        id=adv.id,
        business_id=adv.business_id,
        company_id=adv.company_id,
        driver_id=adv.driver_id,
        amount=float(adv.amount),
        purpose=_enum_val(adv.purpose),
        disbursed_amount=float(adv.disbursed_amount),
        settled_amount=float(adv.settled_amount),
        remaining_balance=float(adv.remaining_balance),
        payment_method=_enum_val(adv.payment_method),
        payment_reference=adv.payment_reference,
        status=_enum_val(adv.status),
        issued_by=adv.issued_by,
        created_at=adv.created_at,
        updated_at=adv.updated_at
    )


# ─── 5. VENDOR DIRECTORY & KYC ────────────────────────────────────────────────

@router.get("/vendors", response_model=PaginatedVendors)
async def list_vendors(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    category: Optional[str] = Query(None),
    kyc_status: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("vendors.view", "payments.view"))
) -> PaginatedVendors:
    """List fleet vendors, fuel stations, workshops with verified KYC status."""
    repo = PaymentRepository(db)
    cid = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    items, total = await repo.list_vendors(
        company_id=cid,
        page=page,
        limit=limit,
        category=category,
        kyc_status=kyc_status,
        search=search
    )
    return PaginatedVendors(
        total=total,
        items=[VendorResponse(**it) for it in items],
        page=page,
        limit=limit
    )


@router.get("/vendors/{vendor_id}", response_model=VendorResponse)
async def get_vendor(
    vendor_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("vendors.view", "payments.view"))
) -> VendorResponse:
    """Fetch vendor details with masked bank account."""
    repo = PaymentRepository(db)
    cid = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    data = await repo.get_vendor_dict(vendor_id=vendor_id, company_id=cid)
    if not data:
        raise HTTPException(status_code=404, detail="Vendor not found.")
    return VendorResponse(**data)


@router.post("/vendors", response_model=VendorResponse, status_code=status.HTTP_201_CREATED)
async def create_vendor(
    payload: VendorCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("vendors.create"))
) -> VendorResponse:
    """Register a new vendor in the fleet directory with duplicate prevention."""
    cid = current_user.company_id
    if not cid:
        raise HTTPException(status_code=400, detail="User must belong to a company.")
    repo = PaymentRepository(db)

    # Prevent accidental duplicate registration in same company
    dup = await repo.find_duplicate_vendor(company_id=cid, data=payload)
    if dup:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Vendor with identical {dup['field']} already exists: '{dup['value']}'"
        )

    v = await repo.create_vendor(company_id=cid, data=payload)
    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=cid,
        actor_user=current_user,
        action="VENDOR_CREATED",
        category="FINANCIAL",
        resource_type="VENDOR",
        resource_id=str(v.id),
        resource_name=v.display_name or v.legal_name,
        new_value={"legal_name": v.legal_name, "category": _enum_val(v.category), "bank_account_masked": v.mask_bank_account()},
    )
    await db.commit()
    data = await repo.get_vendor_dict(v.id, company_id=cid)
    if data:
        return VendorResponse(**data)

    return VendorResponse(
        id=v.id,
        business_id=v.business_id,
        company_id=v.company_id,
        legal_name=v.legal_name,
        display_name=v.display_name,
        category=_enum_val(v.category),
        contact_person=v.contact_person,
        mobile_number=v.mobile_number,
        email=v.email,
        business_address=v.business_address,
        city=v.city,
        state=v.state,
        pincode=v.pincode,
        gstin=v.gstin,
        pan=v.pan,
        bank_account_holder=v.bank_account_holder,
        bank_account_masked=v.mask_bank_account(),
        bank_name=v.bank_name,
        bank_ifsc=v.bank_ifsc,
        upi_id=v.upi_id,
        kyc_status=_enum_val(v.kyc_status),
        kyc_verified_at=v.kyc_verified_at,
        kyc_verified_by=v.kyc_verified_by,
        notes=v.notes,
        is_active=v.is_active,
        total_paid=0.0,
        pending_payouts=0.0,
        created_at=v.created_at,
        updated_at=v.updated_at
    )


@router.put("/vendors/{vendor_id}", response_model=VendorResponse)
@router.patch("/vendors/{vendor_id}", response_model=VendorResponse)
async def update_vendor(
    vendor_id: int,
    payload: VendorUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("vendors.update"))
) -> VendorResponse:
    """Update vendor master data and banking coordinates."""
    repo = PaymentRepository(db)
    cid = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    existing = await repo.get_vendor_by_id(vendor_id=vendor_id, company_id=cid)
    if not existing:
        raise HTTPException(status_code=404, detail="Vendor not found.")

    dup = await repo.find_duplicate_vendor(company_id=existing.company_id, data=payload, exclude_vendor_id=vendor_id)
    if dup:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Another vendor with identical {dup['field']} already exists: '{dup['value']}'"
        )

    v = await repo.update_vendor(vendor_id=vendor_id, data=payload, company_id=cid)
    if not v:
        raise HTTPException(status_code=404, detail="Vendor not found.")
    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=v.company_id,
        actor_user=current_user,
        action="VENDOR_UPDATED",
        category="FINANCIAL",
        resource_type="VENDOR",
        resource_id=str(v.id),
        resource_name=v.display_name or v.legal_name,
        new_value=payload.model_dump(exclude_unset=True),
    )
    await db.commit()

    data = await repo.get_vendor_dict(vendor_id, company_id=cid)
    if data:
        return VendorResponse(**data)

    return VendorResponse(
        id=v.id,
        business_id=v.business_id,
        company_id=v.company_id,
        legal_name=v.legal_name,
        display_name=v.display_name,
        category=_enum_val(v.category),
        contact_person=v.contact_person,
        mobile_number=v.mobile_number,
        email=v.email,
        business_address=v.business_address,
        city=v.city,
        state=v.state,
        pincode=v.pincode,
        gstin=v.gstin,
        pan=v.pan,
        bank_account_holder=v.bank_account_holder,
        bank_account_masked=v.mask_bank_account(),
        bank_name=v.bank_name,
        bank_ifsc=v.bank_ifsc,
        upi_id=v.upi_id,
        kyc_status=_enum_val(v.kyc_status),
        kyc_verified_at=v.kyc_verified_at,
        kyc_verified_by=v.kyc_verified_by,
        notes=v.notes,
        is_active=v.is_active,
        total_paid=0.0,
        pending_payouts=0.0,
        created_at=v.created_at,
        updated_at=v.updated_at
    )


@router.post("/vendors/{vendor_id}/verify", response_model=VendorResponse)
async def verify_vendor_kyc(
    vendor_id: int,
    payload: VendorKycVerifyRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("vendors.approve"))
) -> VendorResponse:
    """Approve or reject vendor KYC verification."""
    repo = PaymentRepository(db)
    cid = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    reviewer_label = _user_label(current_user, "Manager")

    v = await repo.verify_vendor_kyc(
        vendor_id=vendor_id,
        status=payload.status,
        reviewer=reviewer_label,
        rejection_reason=payload.rejection_reason,
        notes=payload.notes,
        company_id=cid
    )
    if not v:
        raise HTTPException(status_code=404, detail="Vendor not found.")
    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=v.company_id,
        actor_user=current_user,
        action="VENDOR_KYC_VERIFIED",
        category="FINANCIAL",
        resource_type="VENDOR",
        resource_id=str(v.id),
        resource_name=v.display_name or v.legal_name,
        new_value={"kyc_status": _enum_val(v.kyc_status), "rejection_reason": payload.rejection_reason},
    )
    await db.commit()

    data = await repo.get_vendor_dict(vendor_id, company_id=cid)
    if data:
        return VendorResponse(**data)

    return VendorResponse(
        id=v.id,
        business_id=v.business_id,
        company_id=v.company_id,
        legal_name=v.legal_name,
        display_name=v.display_name,
        category=_enum_val(v.category),
        contact_person=v.contact_person,
        mobile_number=v.mobile_number,
        email=v.email,
        business_address=v.business_address,
        city=v.city,
        state=v.state,
        pincode=v.pincode,
        gstin=v.gstin,
        pan=v.pan,
        bank_account_holder=v.bank_account_holder,
        bank_account_masked=v.mask_bank_account(),
        bank_name=v.bank_name,
        bank_ifsc=v.bank_ifsc,
        upi_id=v.upi_id,
        kyc_status=_enum_val(v.kyc_status),
        kyc_verified_at=v.kyc_verified_at,
        kyc_verified_by=v.kyc_verified_by,
        notes=v.notes,
        is_active=v.is_active,
        total_paid=0.0,
        pending_payouts=0.0,
        created_at=v.created_at,
        updated_at=v.updated_at
    )


@router.post("/vendors/{vendor_id}/suspend", response_model=VendorResponse)
async def suspend_vendor(
    vendor_id: int,
    reason: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("vendors.deactivate"))
) -> VendorResponse:
    """Suspend vendor and deactivate active profile."""
    repo = PaymentRepository(db)
    cid = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    reviewer_label = _user_label(current_user, "Manager")

    v = await repo.suspend_vendor(vendor_id=vendor_id, company_id=cid, reason=reason, suspended_by=reviewer_label)
    if not v:
        raise HTTPException(status_code=404, detail="Vendor not found.")
    from services.audit_service import record_audit_event
    await record_audit_event(
        db,
        company_id=v.company_id,
        actor_user=current_user,
        action="VENDOR_SUSPENDED",
        category="FINANCIAL",
        resource_type="VENDOR",
        resource_id=str(v.id),
        resource_name=v.display_name or v.legal_name,
        new_value={"is_active": False, "reason": reason},
    )
    await db.commit()

    data = await repo.get_vendor_dict(vendor_id, company_id=cid)
    if data:
        return VendorResponse(**data)

    return VendorResponse(
        id=v.id,
        business_id=v.business_id,
        company_id=v.company_id,
        legal_name=v.legal_name,
        display_name=v.display_name,
        category=_enum_val(v.category),
        contact_person=v.contact_person,
        mobile_number=v.mobile_number,
        email=v.email,
        business_address=v.business_address,
        city=v.city,
        state=v.state,
        pincode=v.pincode,
        gstin=v.gstin,
        pan=v.pan,
        bank_account_holder=v.bank_account_holder,
        bank_account_masked=v.mask_bank_account(),
        bank_name=v.bank_name,
        bank_ifsc=v.bank_ifsc,
        upi_id=v.upi_id,
        kyc_status=_enum_val(v.kyc_status),
        kyc_verified_at=v.kyc_verified_at,
        kyc_verified_by=v.kyc_verified_by,
        notes=v.notes,
        is_active=v.is_active,
        total_paid=0.0,
        pending_payouts=0.0,
        created_at=v.created_at,
        updated_at=v.updated_at
    )


# ─── 6. RECONCILIATION & LEDGER ───────────────────────────────────────────────

@router.get("/reconciliation", response_model=List[ReconciliationRecordResponse])
async def list_reconciliation_records(
    batch_id: Optional[str] = Query(None),
    match_status: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("payments.view"))
) -> List[ReconciliationRecordResponse]:
    """List bank statement line records and match statuses."""
    _require_non_driver(current_user)
    repo = PaymentRepository(db)
    cid = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    records = await repo.list_reconciliation_records(company_id=cid, batch_id=batch_id, match_status=match_status)
    return [ReconciliationRecordResponse.model_validate(r) for r in records]


@router.post("/reconciliation/import")
async def import_reconciliation_statement(
    payload: ReconciliationImportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("payments.create"))
) -> Dict[str, Any]:
    """Import statement batch and perform automated transaction matching."""
    cid = current_user.company_id
    if not cid:
        raise HTTPException(status_code=400, detail="User must belong to a company.")
    repo = PaymentRepository(db)
    batch_id = payload.batch_id or f"batch_{uuid.uuid4().hex[:8]}"
    user_label = _user_label(current_user, "Manager")

    count = await repo.import_reconciliation_records(
        company_id=cid,
        batch_id=batch_id,
        records=payload.records,
        user_name=user_label
    )
    return {"status": "success", "batch_id": batch_id, "imported_count": count}


@router.get("/settlements/trips/{trip_id}")
async def get_trip_settlements(
    trip_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_permission("payments.view", "trips.view"))
) -> Dict[str, Any]:
    """Aggregate all advances, fuel payments, and settlements for a specific trip."""
    _require_non_driver(current_user)
    from models.trip_domain import Trip
    cid = current_user.company_id if current_user.role != UserRole.SUPER_ADMIN else None
    trip = await db.get(Trip, trip_id)
    if not trip or (cid is not None and trip.company_id != cid):
        raise HTTPException(status_code=404, detail="Trip not found")
    stmt_tx = select(PaymentTransaction).where(PaymentTransaction.trip_id == trip_id)
    if cid is not None:
        stmt_tx = stmt_tx.where(PaymentTransaction.company_id == cid)
    txs = (await db.execute(stmt_tx)).scalars().all()

    stmt_adv = select(DriverAdvance).where(DriverAdvance.trip_id == trip_id)
    if cid is not None:
        stmt_adv = stmt_adv.where(DriverAdvance.company_id == cid)
    advs = (await db.execute(stmt_adv)).scalars().all()

    total_disbursed = sum(float(t.net_amount) for t in txs if t.status == PaymentLifecycleStatus.COMPLETED)
    total_advances = sum(float(a.amount) for a in advs)
    total_remaining_advances = sum(float(a.remaining_balance) for a in advs)

    return {
        "trip_id": trip_id,
        "total_disbursed": round(total_disbursed, 2),
        "total_advances": round(total_advances, 2),
        "remaining_advances": round(total_remaining_advances, 2),
        "transactions_count": len(txs),
        "advances_count": len(advs)
    }
