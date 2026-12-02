"""
FleetGuard — Enterprise Payments & Financial Repository
Data access layer for Transactions, Approvals, Advances, Vendors, Proofs, Reconciliation & Ledger.
"""

from typing import Optional, Sequence, Tuple, List, Dict, Any
from datetime import datetime, timezone, timedelta
import uuid

from sqlalchemy import select, func, and_, or_, desc, extract, case, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from models.payment_domain import (
    Vendor, VendorCategory, VendorKycStatus,
    PaymentTransaction, PaymentTransactionType, RecipientType, PaymentMethod,
    PaymentLifecycleStatus, ReconciliationStatus, ProofVerificationStatus,
    PayoutRequest, DriverAdvance, AdvancePurpose, AdvanceStatus,
    PaymentProofDocument, ReconciliationRecord, FinancialLedgerEntry
)
from models.driver_domain import Driver
from models.vehicle_domain import Vehicle
from models.trip_domain import Trip
from models.expense_domain import Expense, PaymentStatus
from schemas.payment_domain import (
    VendorCreateRequest, VendorUpdateRequest,
    PaymentTransactionCreateRequest, PayoutRequestCreateRequest,
    DriverAdvanceCreateRequest, DriverAdvanceSettleRequest
)


def _enum_val(val: Any) -> str:
    """Safely extract primitive value from Python str-Enum (avoids 'EnumClass.VALUE')."""
    if val is None:
        return ""
    return str(val.value) if hasattr(val, "value") else str(val)


class PaymentRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def _validate_tenant_links(
        self,
        company_id: int,
        *,
        driver_id: Optional[int] = None,
        vendor_id: Optional[int] = None,
        vehicle_id: Optional[int] = None,
        trip_id: Optional[int] = None,
        expense_id: Optional[int] = None,
        advance_id: Optional[int] = None,
        payout_request_id: Optional[int] = None,
    ) -> None:
        """Verify all referenced foreign-key entities belong to the calling tenant."""
        checks = [
            (driver_id, Driver, "driver"),
            (vendor_id, Vendor, "vendor"),
            (vehicle_id, Vehicle, "vehicle"),
            (trip_id, Trip, "trip"),
            (expense_id, Expense, "expense"),
            (advance_id, DriverAdvance, "advance"),
            (payout_request_id, PayoutRequest, "payout_request"),
        ]
        for entity_id, model_cls, label in checks:
            if entity_id is not None:
                obj = await self.db.get(model_cls, entity_id)
                if not obj or getattr(obj, "company_id", None) != company_id:
                    raise ValueError(f"Referenced {label} #{entity_id} does not belong to your company")

    # ─── ANALYTICS & KPIS ─────────────────────────────────────────────────────

    async def get_analytics(self, company_id: Optional[int] = None) -> Dict[str, Any]:
        """Aggregate executive financial metrics across settlements, approvals, advances and vendors."""
        now = datetime.now(timezone.utc)
        today_start = datetime(now.year, now.month, now.day, 0, 0, 0, tzinfo=timezone.utc)
        month_start = datetime(now.year, now.month, 1, 0, 0, 0, tzinfo=timezone.utc)

        # 1. Disbursed Today
        q_today = select(func.coalesce(func.sum(PaymentTransaction.net_amount), 0.0)).where(
            PaymentTransaction.status == PaymentLifecycleStatus.COMPLETED,
            PaymentTransaction.transaction_date >= today_start
        )
        if company_id is not None:
            q_today = q_today.where(PaymentTransaction.company_id == company_id)
        disbursed_today = float((await self.db.execute(q_today)).scalar() or 0.0)

        # 2. Disbursed Month
        q_month = select(func.coalesce(func.sum(PaymentTransaction.net_amount), 0.0)).where(
            PaymentTransaction.status == PaymentLifecycleStatus.COMPLETED,
            PaymentTransaction.transaction_date >= month_start
        )
        if company_id is not None:
            q_month = q_month.where(PaymentTransaction.company_id == company_id)
        disbursed_month = float((await self.db.execute(q_month)).scalar() or 0.0)

        # 3. Pending Approvals (Count & Amount)
        q_appr = select(
            func.count(PayoutRequest.id).label("cnt"),
            func.coalesce(func.sum(PayoutRequest.amount), 0.0).label("amt")
        ).where(PayoutRequest.status == "PENDING")
        if company_id is not None:
            q_appr = q_appr.where(PayoutRequest.company_id == company_id)
        appr_res = (await self.db.execute(q_appr)).first()
        pending_count = int(appr_res.cnt or 0) if appr_res else 0
        pending_amount = float(appr_res.amt or 0.0) if appr_res else 0.0

        # 4. Active Driver Advances
        q_adv = select(
            func.count(DriverAdvance.id).label("cnt"),
            func.coalesce(func.sum(DriverAdvance.remaining_balance), 0.0).label("amt")
        ).where(
            DriverAdvance.status.in_([AdvanceStatus.DISBURSED, AdvanceStatus.PARTIALLY_SETTLED]),
            DriverAdvance.remaining_balance > 0
        )
        if company_id is not None:
            q_adv = q_adv.where(DriverAdvance.company_id == company_id)
        adv_res = (await self.db.execute(q_adv)).first()
        active_adv_count = int(adv_res.cnt or 0) if adv_res else 0
        active_adv_amount = float(adv_res.amt or 0.0) if adv_res else 0.0

        # 5. Vendors (Verified & Active vs Total)
        q_ven = select(
            func.count(Vendor.id).label("total"),
            func.coalesce(
                func.sum(
                    case(
                        (and_(Vendor.kyc_status == VendorKycStatus.VERIFIED, Vendor.is_active == True), 1),
                        else_=0,
                    )
                ),
                0,
            ).label("verified"),
        )
        if company_id is not None:
            q_ven = q_ven.where(Vendor.company_id == company_id)
        ven_res = (await self.db.execute(q_ven)).first()
        total_vendors = int(ven_res.total or 0) if ven_res else 0
        verified_vendors = int(ven_res.verified or 0) if ven_res else 0

        # 6. Reconciliation Stats
        q_rec = select(
            func.coalesce(func.sum(case((ReconciliationRecord.match_status == ReconciliationStatus.MATCHED, 1), else_=0)), 0).label("matched"),
            func.coalesce(func.sum(case((ReconciliationRecord.match_status == ReconciliationStatus.DISCREPANCY, 1), else_=0)), 0).label("discrepancy")
        )
        if company_id is not None:
            q_rec = q_rec.where(ReconciliationRecord.company_id == company_id)
        rec_res = (await self.db.execute(q_rec)).first()
        rec_matched = int(rec_res.matched or 0) if rec_res else 0
        rec_discrepancy = int(rec_res.discrepancy or 0) if rec_res else 0

        # 7. Total Outstanding Liability (Pending payouts + Unpaid approved expenses)
        q_unpaid_exp = select(func.coalesce(func.sum(Expense.amount), 0.0)).where(
            Expense.status == "APPROVED",
            Expense.payment_status != "PAID"
        )
        if company_id is not None:
            q_unpaid_exp = q_unpaid_exp.where(Expense.company_id == company_id)
        unpaid_exp_amount = float((await self.db.execute(q_unpaid_exp)).scalar() or 0.0)
        total_outstanding = pending_amount + unpaid_exp_amount

        # 8. Payment Method Distribution
        q_method = select(
            PaymentTransaction.payment_method,
            func.coalesce(func.sum(PaymentTransaction.net_amount), 0.0).label("total")
        ).where(PaymentTransaction.status == PaymentLifecycleStatus.COMPLETED)
        if company_id is not None:
            q_method = q_method.where(PaymentTransaction.company_id == company_id)
        q_method = q_method.group_by(PaymentTransaction.payment_method)
        method_dist = {_enum_val(r[0]): float(r[1]) for r in (await self.db.execute(q_method)).all()}

        # 9. Category Distribution
        q_cat = select(
            PaymentTransaction.transaction_type,
            func.coalesce(func.sum(PaymentTransaction.net_amount), 0.0).label("total")
        ).where(PaymentTransaction.status == PaymentLifecycleStatus.COMPLETED)
        if company_id is not None:
            q_cat = q_cat.where(PaymentTransaction.company_id == company_id)
        q_cat = q_cat.group_by(PaymentTransaction.transaction_type)
        cat_dist = {_enum_val(r[0]): float(r[1]) for r in (await self.db.execute(q_cat)).all()}

        # 10. Recent Daily Trends (Past 7 days)
        seven_days_ago = now - timedelta(days=7)
        q_trends = select(
            func.date(PaymentTransaction.transaction_date).label("tx_date"),
            func.coalesce(func.sum(PaymentTransaction.net_amount), 0.0).label("total"),
            func.count(PaymentTransaction.id).label("count")
        ).where(
            PaymentTransaction.status == PaymentLifecycleStatus.COMPLETED,
            PaymentTransaction.transaction_date >= seven_days_ago
        )
        if company_id is not None:
            q_trends = q_trends.where(PaymentTransaction.company_id == company_id)
        q_trends = q_trends.group_by(func.date(PaymentTransaction.transaction_date)).order_by(func.date(PaymentTransaction.transaction_date))
        trends = [{"date": str(r[0]), "amount": float(r[1]), "count": int(r[2])} for r in (await self.db.execute(q_trends)).all()]

        return {
            "disbursed_today": round(disbursed_today, 2),
            "disbursed_this_month": round(disbursed_month, 2),
            "pending_approvals_count": pending_count,
            "pending_approvals_amount": round(pending_amount, 2),
            "total_outstanding_amount": round(total_outstanding, 2),
            "active_advances_amount": round(active_adv_amount, 2),
            "active_advances_count": active_adv_count,
            "verified_vendors_count": verified_vendors,
            "total_vendors_count": total_vendors,
            "reconciliation_matched_count": rec_matched,
            "reconciliation_discrepancy_count": rec_discrepancy,
            "method_distribution": method_dist,
            "category_distribution": cat_dist,
            "recent_trends": trends
        }

    # ─── TRANSACTIONS ─────────────────────────────────────────────────────────

    async def list_transactions(
        self,
        company_id: Optional[int] = None,
        page: int = 1,
        limit: int = 20,
        transaction_type: Optional[str] = None,
        recipient_type: Optional[str] = None,
        status: Optional[str] = None,
        payment_method: Optional[str] = None,
        driver_id: Optional[int] = None,
        vendor_id: Optional[int] = None,
        search: Optional[str] = None
    ) -> Tuple[List[Dict[str, Any]], int]:
        """Fetch transactions with entity details, search, filters and pagination."""
        offset = (page - 1) * limit
        conditions = []

        if company_id is not None:
            conditions.append(PaymentTransaction.company_id == company_id)
        if transaction_type:
            conditions.append(PaymentTransaction.transaction_type == transaction_type)
        if recipient_type:
            conditions.append(PaymentTransaction.recipient_type == recipient_type)
        if status:
            conditions.append(PaymentTransaction.status == status)
        if payment_method:
            conditions.append(PaymentTransaction.payment_method == payment_method)
        if driver_id:
            conditions.append(PaymentTransaction.driver_id == driver_id)
        if vendor_id:
            conditions.append(PaymentTransaction.vendor_id == vendor_id)
        if search:
            s = f"%{search.strip()}%"
            conditions.append(
                or_(
                    PaymentTransaction.recipient_name.ilike(s),
                    PaymentTransaction.business_id.ilike(s),
                    PaymentTransaction.payment_reference.ilike(s),
                    PaymentTransaction.remarks.ilike(s)
                )
            )

        # Count total
        count_stmt = select(func.count(PaymentTransaction.id))
        if conditions:
            count_stmt = count_stmt.where(and_(*conditions))
        total = (await self.db.execute(count_stmt)).scalar() or 0

        # Query items with relations
        stmt = (
            select(
                PaymentTransaction,
                Driver.name.label("driver_name"),
                Vendor.display_name.label("vendor_name"),
                Vehicle.registration_number.label("vehicle_plate"),
                Trip.trip_id.label("trip_code")
            )
            .outerjoin(Driver, PaymentTransaction.driver_id == Driver.id)
            .outerjoin(Vendor, PaymentTransaction.vendor_id == Vendor.id)
            .outerjoin(Vehicle, PaymentTransaction.vehicle_id == Vehicle.id)
            .outerjoin(Trip, PaymentTransaction.trip_id == Trip.id)
            .options(selectinload(PaymentTransaction.proofs))
        )
        if conditions:
            stmt = stmt.where(and_(*conditions))
        stmt = stmt.order_by(desc(PaymentTransaction.transaction_date)).offset(offset).limit(limit)

        result = await self.db.execute(stmt)
        items = []
        for row in result.all():
            tx = row[0]
            d_name = row[1]
            v_name = row[2]
            veh_plate = row[3]
            t_code = row[4]

            proof_list = []
            if tx.proofs:
                for p in tx.proofs:
                    proof_list.append({
                        "id": p.id,
                        "company_id": p.company_id,
                        "transaction_id": p.transaction_id,
                        "payout_request_id": p.payout_request_id,
                        "payment_method": p.payment_method,
                        "document_name": p.document_name,
                        "file_url": p.file_url,
                        "storage_reference": p.storage_reference,
                        "mime_type": p.mime_type,
                        "file_size_bytes": p.file_size_bytes,
                        "uploaded_by": p.uploaded_by,
                        "verification_status": _enum_val(p.verification_status),
                        "verified_by": p.verified_by,
                        "verified_at": p.verified_at,
                        "verification_remarks": p.verification_remarks,
                        "created_at": p.created_at,
                    })

            items.append({
                "id": tx.id,
                "business_id": tx.business_id,
                "company_id": tx.company_id,
                "transaction_type": _enum_val(tx.transaction_type),
                "recipient_type": _enum_val(tx.recipient_type),
                "recipient_name": tx.recipient_name,
                "recipient_id": tx.recipient_id,
                "driver_id": tx.driver_id,
                "vendor_id": tx.vendor_id,
                "vehicle_id": tx.vehicle_id,
                "trip_id": tx.trip_id,
                "expense_id": tx.expense_id,
                "advance_id": tx.advance_id,
                "payout_request_id": tx.payout_request_id,
                "gross_amount": float(tx.gross_amount),
                "deductions": float(tx.deductions or 0.0),
                "adjustments": float(tx.adjustments or 0.0),
                "net_amount": float(tx.net_amount),
                "currency": tx.currency,
                "payment_method": _enum_val(tx.payment_method),
                "payment_reference": tx.payment_reference,
                "method_details": tx.method_details or {},
                "status": _enum_val(tx.status),
                "reconciliation_status": _enum_val(tx.reconciliation_status),
                "proof_status": _enum_val(tx.proof_status),
                "transaction_date": tx.transaction_date,
                "initiated_by": tx.initiated_by,
                "approved_by": tx.approved_by,
                "approved_at": tx.approved_at,
                "executed_at": tx.executed_at,
                "failure_reason": tx.failure_reason,
                "remarks": tx.remarks,
                "driver_name": d_name,
                "vendor_name": v_name,
                "vehicle_plate": veh_plate,
                "trip_code": t_code,
                "proof_count": len(proof_list),
                "proofs": proof_list,
                "created_at": tx.created_at,
                "updated_at": tx.updated_at,
            })

        return items, total

    async def get_transaction_by_id(self, transaction_id: int, company_id: Optional[int] = None) -> Optional[PaymentTransaction]:
        stmt = (
            select(PaymentTransaction)
            .options(selectinload(PaymentTransaction.proofs), selectinload(PaymentTransaction.vendor))
            .where(PaymentTransaction.id == transaction_id)
        )
        if company_id is not None:
            stmt = stmt.where(PaymentTransaction.company_id == company_id)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_transaction_dict(self, transaction_id: int, company_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
        stmt = (
            select(
                PaymentTransaction,
                Driver.name.label("driver_name"),
                Vendor.display_name.label("vendor_name"),
                Vehicle.registration_number.label("vehicle_plate"),
                Trip.trip_id.label("trip_code"),
            )
            .outerjoin(Driver, PaymentTransaction.driver_id == Driver.id)
            .outerjoin(Vendor, PaymentTransaction.vendor_id == Vendor.id)
            .outerjoin(Vehicle, PaymentTransaction.vehicle_id == Vehicle.id)
            .outerjoin(Trip, PaymentTransaction.trip_id == Trip.id)
            .options(selectinload(PaymentTransaction.proofs))
            .where(PaymentTransaction.id == transaction_id)
        )
        if company_id is not None:
            stmt = stmt.where(PaymentTransaction.company_id == company_id)
        row = (await self.db.execute(stmt)).first()
        if not row:
            return None
        tx, d_name, v_name, veh_plate, t_code = row
        proof_list = [
            {
                "id": p.id,
                "company_id": p.company_id,
                "transaction_id": p.transaction_id,
                "payout_request_id": p.payout_request_id,
                "payment_method": _enum_val(p.payment_method),
                "document_name": p.document_name,
                "file_url": p.file_url,
                "storage_reference": p.storage_reference,
                "mime_type": p.mime_type,
                "file_size_bytes": p.file_size_bytes,
                "uploaded_by": p.uploaded_by,
                "verification_status": _enum_val(p.verification_status),
                "verified_by": p.verified_by,
                "verified_at": p.verified_at,
                "verification_remarks": p.verification_remarks,
                "created_at": p.created_at,
            }
            for p in (tx.proofs or [])
        ]
        return {
            "id": tx.id,
            "business_id": tx.business_id,
            "company_id": tx.company_id,
            "transaction_type": _enum_val(tx.transaction_type),
            "recipient_type": _enum_val(tx.recipient_type),
            "recipient_name": tx.recipient_name,
            "recipient_id": tx.recipient_id,
            "driver_id": tx.driver_id,
            "vendor_id": tx.vendor_id,
            "vehicle_id": tx.vehicle_id,
            "trip_id": tx.trip_id,
            "expense_id": tx.expense_id,
            "advance_id": tx.advance_id,
            "payout_request_id": tx.payout_request_id,
            "gross_amount": float(tx.gross_amount),
            "deductions": float(tx.deductions or 0.0),
            "adjustments": float(tx.adjustments or 0.0),
            "net_amount": float(tx.net_amount),
            "currency": tx.currency,
            "payment_method": _enum_val(tx.payment_method),
            "payment_reference": tx.payment_reference,
            "method_details": tx.method_details or {},
            "status": _enum_val(tx.status),
            "reconciliation_status": _enum_val(tx.reconciliation_status),
            "proof_status": _enum_val(tx.proof_status),
            "transaction_date": tx.transaction_date,
            "initiated_by": tx.initiated_by,
            "approved_by": tx.approved_by,
            "approved_at": tx.approved_at,
            "executed_at": tx.executed_at,
            "failure_reason": tx.failure_reason,
            "remarks": tx.remarks,
            "driver_name": d_name,
            "vendor_name": v_name,
            "vehicle_plate": veh_plate,
            "trip_code": t_code,
            "proof_count": len(proof_list),
            "proofs": proof_list,
            "created_at": tx.created_at,
            "updated_at": tx.updated_at,
        }

    async def create_transaction(
        self,
        company_id: int,
        data: PaymentTransactionCreateRequest,
        initiated_by: str
    ) -> PaymentTransaction:
        """Create authoritative transaction record with automatic ledger posting."""
        await self._validate_tenant_links(
            company_id,
            driver_id=data.driver_id,
            vendor_id=data.vendor_id,
            vehicle_id=data.vehicle_id,
            trip_id=data.trip_id,
            expense_id=data.expense_id,
            advance_id=data.advance_id,
            payout_request_id=data.payout_request_id,
        )
        net = data.net_amount
        if net is None:
            net = float(data.gross_amount) - float(data.deductions or 0.0) + float(data.adjustments or 0.0)

        # FinTech Proof Validation Rule
        req_proof = PaymentMethod.requires_proof(data.payment_method)
        has_proof = bool(data.proof_document_url)

        initial_status = PaymentLifecycleStatus.COMPLETED
        if req_proof and not has_proof:
            initial_proof_status = ProofVerificationStatus.PENDING_UPLOAD
        elif has_proof:
            initial_proof_status = ProofVerificationStatus.UPLOADED
        else:
            initial_proof_status = ProofVerificationStatus.NOT_REQUIRED

        tx = PaymentTransaction(
            company_id=company_id,
            transaction_type=PaymentTransactionType.normalize(data.transaction_type),
            recipient_type=RecipientType(data.recipient_type) if data.recipient_type in RecipientType.__members__ else RecipientType.OTHER,
            recipient_name=data.recipient_name,
            recipient_id=data.recipient_id,
            driver_id=data.driver_id,
            vendor_id=data.vendor_id,
            vehicle_id=data.vehicle_id,
            trip_id=data.trip_id,
            expense_id=data.expense_id,
            advance_id=data.advance_id,
            payout_request_id=data.payout_request_id,
            gross_amount=data.gross_amount,
            deductions=data.deductions or 0.0,
            adjustments=data.adjustments or 0.0,
            net_amount=net,
            currency="INR",
            payment_method=PaymentMethod(data.payment_method) if data.payment_method in PaymentMethod.__members__ else PaymentMethod.UPI,
            payment_reference=data.payment_reference,
            method_details=data.method_details or {},
            status=initial_status,
            reconciliation_status=ReconciliationStatus.UNRECONCILED,
            proof_status=initial_proof_status,
            transaction_date=datetime.now(timezone.utc),
            initiated_by=initiated_by,
            executed_at=datetime.now(timezone.utc) if initial_status == PaymentLifecycleStatus.COMPLETED else None,
            remarks=data.remarks
        )
        self.db.add(tx)
        await self.db.flush()

        # If proof URL was provided, create proof record
        if data.proof_document_url:
            proof = PaymentProofDocument(
                company_id=company_id,
                transaction_id=tx.id,
                payment_method=_enum_val(tx.payment_method),
                document_name=data.proof_document_name or f"proof_{tx.business_id}.pdf",
                file_url=data.proof_document_url,
                storage_reference=data.proof_document_url,
                mime_type="application/pdf" if data.proof_document_url.endswith(".pdf") else "image/jpeg",
                file_size_bytes=1024,
                uploaded_by=initiated_by,
                verification_status=ProofVerificationStatus.UPLOADED
            )
            self.db.add(proof)

        # Update linked expense if passed
        if data.expense_id:
            exp_stmt = (
                update(Expense)
                .where(Expense.id == data.expense_id, Expense.company_id == company_id)
                .values(
                    payment_status="PAID",
                    paid_at=datetime.now(timezone.utc),
                    paid_by=initiated_by,
                    payment_reference=data.payment_reference or tx.business_id
                )
            )
            await self.db.execute(exp_stmt)

        # Post balanced double-entry ledger entry
        debit_code = "EXP_OPS" if tx.transaction_type != PaymentTransactionType.DRIVER_ADVANCE else "ADV_DRIVER"
        credit_code = f"BANK_{_enum_val(tx.payment_method)}"
        ledger_debit = FinancialLedgerEntry(
            company_id=company_id,
            transaction_id=tx.id,
            account_code=debit_code,
            account_name=f"{tx.transaction_type.value} Expense/Asset",
            debit_amount=net,
            credit_amount=0.0,
            description=f"Debit for payout {tx.business_id} to {tx.recipient_name}"
        )
        ledger_credit = FinancialLedgerEntry(
            company_id=company_id,
            transaction_id=tx.id,
            account_code=credit_code,
            account_name=f"Disbursement ({tx.payment_method.value})",
            debit_amount=0.0,
            credit_amount=net,
            description=f"Credit disbursement {tx.business_id} to {tx.recipient_name}"
        )
        self.db.add_all([ledger_debit, ledger_credit])

        await self.db.commit()
        await self.db.refresh(tx)
        return tx

    # ─── PAYOUT REQUESTS / APPROVALS ──────────────────────────────────────────

    async def list_payout_requests(
        self,
        company_id: Optional[int] = None,
        page: int = 1,
        limit: int = 20,
        status: Optional[str] = None,
        request_type: Optional[str] = None,
        priority: Optional[str] = None
    ) -> Tuple[List[PayoutRequest], int]:
        offset = (page - 1) * limit
        conditions = []
        if company_id is not None:
            conditions.append(PayoutRequest.company_id == company_id)
        if status:
            conditions.append(PayoutRequest.status == status)
        if request_type:
            conditions.append(PayoutRequest.request_type == request_type)
        if priority:
            conditions.append(PayoutRequest.priority == priority)

        count_stmt = select(func.count(PayoutRequest.id))
        if conditions:
            count_stmt = count_stmt.where(and_(*conditions))
        total = (await self.db.execute(count_stmt)).scalar() or 0

        stmt = select(PayoutRequest)
        if conditions:
            stmt = stmt.where(and_(*conditions))
        stmt = stmt.order_by(desc(PayoutRequest.requested_at)).offset(offset).limit(limit)

        result = await self.db.execute(stmt)
        return list(result.scalars().all()), total

    async def create_payout_request(
        self,
        company_id: int,
        data: PayoutRequestCreateRequest,
        requested_by: str
    ) -> PayoutRequest:
        await self._validate_tenant_links(
            company_id,
            driver_id=data.driver_id,
            vendor_id=data.vendor_id,
            vehicle_id=data.vehicle_id,
            trip_id=data.trip_id,
            expense_id=data.expense_id,
        )
        req = PayoutRequest(
            company_id=company_id,
            request_type=data.request_type,
            recipient_type=RecipientType(data.recipient_type) if data.recipient_type in RecipientType.__members__ else RecipientType.OTHER,
            recipient_name=data.recipient_name,
            recipient_id=data.recipient_id,
            driver_id=data.driver_id,
            vendor_id=data.vendor_id,
            expense_id=data.expense_id,
            trip_id=data.trip_id,
            vehicle_id=data.vehicle_id,
            amount=data.amount,
            proposed_payment_method=PaymentMethod(data.proposed_payment_method) if data.proposed_payment_method in PaymentMethod.__members__ else PaymentMethod.UPI,
            priority=data.priority,
            status="PENDING",
            requested_by=requested_by,
            requested_at=datetime.now(timezone.utc),
            reviewer_remarks=data.reviewer_remarks
        )
        self.db.add(req)
        await self.db.commit()
        await self.db.refresh(req)
        return req

    async def review_payout_request(
        self,
        request_id: int,
        decision: str,
        reviewer: str,
        remarks: Optional[str] = None,
        rejection_reason: Optional[str] = None,
        payment_method: Optional[str] = None,
        payment_reference: Optional[str] = None,
        proof_document_url: Optional[str] = None,
        company_id: Optional[int] = None
    ) -> Optional[PayoutRequest]:
        stmt = select(PayoutRequest).where(PayoutRequest.id == request_id)
        if company_id is not None:
            stmt = stmt.where(PayoutRequest.company_id == company_id)
        req = (await self.db.execute(stmt)).scalar_one_or_none()
        if not req:
            return None

        now = datetime.now(timezone.utc)
        req.reviewed_by = reviewer
        req.reviewed_at = now
        req.reviewer_remarks = remarks

        if decision.upper() == "APPROVE":
            req.status = "APPROVED"
            method_str = payment_method or str(req.proposed_payment_method.value)
            
            # Create transaction immediately upon approval
            tx_data = PaymentTransactionCreateRequest(
                transaction_type=req.request_type,
                recipient_type=str(req.recipient_type.value),
                recipient_name=req.recipient_name,
                recipient_id=req.recipient_id,
                driver_id=req.driver_id,
                vendor_id=req.vendor_id,
                vehicle_id=req.vehicle_id,
                trip_id=req.trip_id,
                expense_id=req.expense_id,
                payout_request_id=req.id,
                gross_amount=float(req.amount),
                net_amount=float(req.amount),
                payment_method=method_str,
                payment_reference=payment_reference,
                proof_document_url=proof_document_url,
                remarks=remarks or f"Approved payout for request {req.business_id}"
            )
            tx = await self.create_transaction(req.company_id, tx_data, initiated_by=reviewer)
            req.created_transaction_id = tx.id
            req.status = "EXECUTED"
        elif decision.upper() in ("REQUEST_CORRECTION", "CORRECTION"):
            req.status = "PENDING"
            req.reviewer_remarks = remarks or rejection_reason or "Correction requested by manager"
        else:
            req.status = "REJECTED"
            req.rejection_reason = rejection_reason or remarks or "Rejected by manager"

        await self.db.commit()
        await self.db.refresh(req)
        return req

    # ─── DRIVER ADVANCES ──────────────────────────────────────────────────────

    async def list_driver_advances(
        self,
        company_id: Optional[int] = None,
        page: int = 1,
        limit: int = 20,
        driver_id: Optional[int] = None,
        status: Optional[str] = None
    ) -> Tuple[List[Dict[str, Any]], int]:
        offset = (page - 1) * limit
        conditions = []
        if company_id is not None:
            conditions.append(DriverAdvance.company_id == company_id)
        if driver_id:
            conditions.append(DriverAdvance.driver_id == driver_id)
        if status:
            conditions.append(DriverAdvance.status == status)

        count_stmt = select(func.count(DriverAdvance.id))
        if conditions:
            count_stmt = count_stmt.where(and_(*conditions))
        total = (await self.db.execute(count_stmt)).scalar() or 0

        stmt = (
            select(
                DriverAdvance,
                Driver.name.label("driver_name"),
                Driver.phone_number.label("driver_phone"),
                Vehicle.registration_number.label("vehicle_plate")
            )
            .outerjoin(Driver, DriverAdvance.driver_id == Driver.id)
            .outerjoin(Vehicle, DriverAdvance.vehicle_id == Vehicle.id)
        )
        if conditions:
            stmt = stmt.where(and_(*conditions))
        stmt = stmt.order_by(desc(DriverAdvance.created_at)).offset(offset).limit(limit)

        result = await self.db.execute(stmt)
        items = []
        for row in result.all():
            adv = row[0]
            d_name = row[1]
            d_phone = row[2]
            v_plate = row[3]
            items.append({
                "id": adv.id,
                "business_id": adv.business_id,
                "company_id": adv.company_id,
                "driver_id": adv.driver_id,
                "driver_name": d_name,
                "driver_phone": d_phone,
                "vehicle_id": adv.vehicle_id,
                "vehicle_plate": v_plate,
                "trip_id": adv.trip_id,
                "amount": float(adv.amount),
                "purpose": _enum_val(adv.purpose),
                "disbursed_amount": float(adv.disbursed_amount),
                "settled_amount": float(adv.settled_amount),
                "remaining_balance": float(adv.remaining_balance),
                "payment_method": _enum_val(adv.payment_method),
                "payment_reference": adv.payment_reference,
                "status": _enum_val(adv.status),
                "expected_settlement_date": adv.expected_settlement_date,
                "issued_by": adv.issued_by,
                "approved_by": adv.approved_by,
                "disbursed_at": adv.disbursed_at,
                "settled_at": adv.settled_at,
                "remarks": adv.remarks,
                "created_at": adv.created_at,
                "updated_at": adv.updated_at,
            })
        return items, total

    async def create_driver_advance(
        self,
        company_id: int,
        data: DriverAdvanceCreateRequest,
        issued_by: str
    ) -> DriverAdvance:
        d = await self.db.get(Driver, data.driver_id)
        if not d or (d.company_id is not None and d.company_id != company_id):
            raise LookupError("Driver not found in this fleet company.")
        await self._validate_tenant_links(
            company_id,
            vehicle_id=data.vehicle_id,
            trip_id=data.trip_id,
        )

        now = datetime.now(timezone.utc)
        adv = DriverAdvance(
            company_id=company_id,
            driver_id=data.driver_id,
            vehicle_id=data.vehicle_id,
            trip_id=data.trip_id,
            amount=data.amount,
            purpose=AdvancePurpose(data.purpose) if data.purpose in AdvancePurpose.__members__ else AdvancePurpose.TRIP_EXPENSES,
            disbursed_amount=data.amount,
            settled_amount=0.00,
            remaining_balance=data.amount,
            payment_method=PaymentMethod(data.payment_method) if data.payment_method in PaymentMethod.__members__ else PaymentMethod.CASH,
            payment_reference=data.payment_reference,
            status=AdvanceStatus.DISBURSED,
            expected_settlement_date=data.expected_settlement_date,
            issued_by=issued_by,
            disbursed_at=now,
            remarks=data.remarks
        )
        self.db.add(adv)
        await self.db.flush()

        driver_name = d.name or f"Driver #{data.driver_id}"

        # Create linked payment transaction
        tx_data = PaymentTransactionCreateRequest(
            transaction_type=PaymentTransactionType.DRIVER_ADVANCE.value,
            recipient_type="DRIVER",
            recipient_name=driver_name,
            recipient_id=data.driver_id,
            driver_id=data.driver_id,
            vehicle_id=data.vehicle_id,
            trip_id=data.trip_id,
            advance_id=adv.id,
            gross_amount=data.amount,
            net_amount=data.amount,
            payment_method=data.payment_method,
            payment_reference=data.payment_reference,
            remarks=f"Advance #{adv.business_id}: {data.remarks or 'Trip advance'}"
        )
        await self.create_transaction(company_id, tx_data, initiated_by=issued_by)

        await self.db.commit()
        await self.db.refresh(adv)
        return adv

    async def settle_driver_advance(
        self,
        advance_id: int,
        settle_amount: float,
        settled_by: str,
        expense_id: Optional[int] = None,
        remarks: Optional[str] = None,
        company_id: Optional[int] = None
    ) -> Optional[DriverAdvance]:
        stmt = select(DriverAdvance).where(DriverAdvance.id == advance_id)
        if company_id is not None:
            stmt = stmt.where(DriverAdvance.company_id == company_id)
        adv = (await self.db.execute(stmt)).scalar_one_or_none()
        if not adv:
            return None
        if float(adv.remaining_balance) <= 0:
            raise ValueError("This driver advance has already been fully settled.")
        if float(settle_amount) <= 0:
            raise ValueError("Settlement amount must be strictly greater than zero.")
        await self._validate_tenant_links(
            adv.company_id,
            expense_id=expense_id,
        )

        settle_val = min(float(settle_amount), float(adv.remaining_balance))
        new_settled = float(adv.settled_amount) + settle_val
        new_remaining = float(adv.remaining_balance) - settle_val

        adv.settled_amount = round(new_settled, 2)
        adv.remaining_balance = round(max(new_remaining, 0.0), 2)

        if adv.remaining_balance <= 0.01:
            adv.status = AdvanceStatus.SETTLED
            adv.settled_at = datetime.now(timezone.utc)
        else:
            adv.status = AdvanceStatus.PARTIALLY_SETTLED

        # Create settlement transaction record
        tx = PaymentTransaction(
            company_id=adv.company_id,
            transaction_type=PaymentTransactionType.DRIVER_SETTLEMENT,
            recipient_type=RecipientType.DRIVER,
            recipient_name=f"Driver #{adv.driver_id}",
            recipient_id=adv.driver_id,
            driver_id=adv.driver_id,
            advance_id=adv.id,
            expense_id=expense_id,
            gross_amount=settle_val,
            deductions=0.0,
            adjustments=0.0,
            net_amount=settle_val,
            currency="INR",
            payment_method=PaymentMethod.CASH,
            payment_reference=f"SETTLE-{adv.business_id}",
            status=PaymentLifecycleStatus.COMPLETED,
            reconciliation_status=ReconciliationStatus.MATCHED,
            proof_status=ProofVerificationStatus.NOT_REQUIRED,
            transaction_date=datetime.now(timezone.utc),
            initiated_by=settled_by,
            executed_at=datetime.now(timezone.utc),
            remarks=remarks or f"Settlement towards Advance {adv.business_id}"
        )
        self.db.add(tx)

        await self.db.commit()
        await self.db.refresh(adv)
        return adv

    # ─── VENDORS ──────────────────────────────────────────────────────────────

    async def list_vendors(
        self,
        company_id: Optional[int] = None,
        page: int = 1,
        limit: int = 20,
        category: Optional[str] = None,
        kyc_status: Optional[str] = None,
        search: Optional[str] = None
    ) -> Tuple[List[Dict[str, Any]], int]:
        offset = (page - 1) * limit
        conditions = []
        if company_id is not None:
            conditions.append(Vendor.company_id == company_id)
        if category:
            conditions.append(Vendor.category == category)
        if kyc_status:
            conditions.append(Vendor.kyc_status == kyc_status)
        if search:
            s = f"%{search.strip()}%"
            conditions.append(
                or_(
                    Vendor.display_name.ilike(s),
                    Vendor.legal_name.ilike(s),
                    Vendor.contact_person.ilike(s),
                    Vendor.mobile_number.ilike(s),
                    Vendor.gstin.ilike(s),
                    Vendor.pan.ilike(s)
                )
            )

        count_stmt = select(func.count(Vendor.id))
        if conditions:
            count_stmt = count_stmt.where(and_(*conditions))
        total = (await self.db.execute(count_stmt)).scalar() or 0

        stmt = select(Vendor)
        if conditions:
            stmt = stmt.where(and_(*conditions))
        stmt = stmt.order_by(desc(Vendor.created_at)).offset(offset).limit(limit)

        result = await self.db.execute(stmt)
        vendors = result.scalars().all()

        items = []
        for v in vendors:
            # Aggregate total paid to this vendor
            q_paid = select(func.coalesce(func.sum(PaymentTransaction.net_amount), 0.0)).where(
                PaymentTransaction.vendor_id == v.id,
                PaymentTransaction.status == PaymentLifecycleStatus.COMPLETED
            )
            total_paid = float((await self.db.execute(q_paid)).scalar() or 0.0)

            # Aggregate pending payouts
            q_pending = select(func.coalesce(func.sum(PayoutRequest.amount), 0.0)).where(
                PayoutRequest.vendor_id == v.id,
                PayoutRequest.status == "PENDING"
            )
            pending_payouts = float((await self.db.execute(q_pending)).scalar() or 0.0)

            items.append({
                "id": v.id,
                "business_id": v.business_id,
                "company_id": v.company_id,
                "legal_name": v.legal_name,
                "display_name": v.display_name,
                "category": _enum_val(v.category),
                "contact_person": v.contact_person,
                "mobile_number": v.mobile_number,
                "email": v.email,
                "business_address": v.business_address,
                "city": v.city,
                "state": v.state,
                "pincode": v.pincode,
                "gstin": v.gstin,
                "pan": v.pan,
                "bank_account_holder": v.bank_account_holder,
                "bank_account_masked": v.mask_bank_account(),
                "bank_name": v.bank_name,
                "bank_ifsc": v.bank_ifsc,
                "upi_id": v.upi_id,
                "kyc_status": _enum_val(v.kyc_status),
                "kyc_verified_at": v.kyc_verified_at,
                "kyc_verified_by": v.kyc_verified_by,
                "kyc_rejection_reason": v.kyc_rejection_reason,
                "kyc_documents": v.kyc_documents or {},
                "notes": v.notes,
                "is_active": v.is_active,
                "total_paid": round(total_paid, 2),
                "pending_payouts": round(pending_payouts, 2),
                "created_at": v.created_at,
                "updated_at": v.updated_at,
            })
        return items, total

    async def get_vendor_by_id(self, vendor_id: int, company_id: Optional[int] = None) -> Optional[Vendor]:
        stmt = select(Vendor).where(Vendor.id == vendor_id)
        if company_id is not None:
            stmt = stmt.where(Vendor.company_id == company_id)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_vendor_dict(self, vendor_id: int, company_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
        v = await self.get_vendor_by_id(vendor_id, company_id)
        if not v:
            return None
        # Aggregate total paid to this vendor
        q_paid = select(func.coalesce(func.sum(PaymentTransaction.net_amount), 0.0)).where(
            PaymentTransaction.vendor_id == v.id,
            PaymentTransaction.status == PaymentLifecycleStatus.COMPLETED
        )
        total_paid = float((await self.db.execute(q_paid)).scalar() or 0.0)

        # Aggregate pending payouts
        q_pending = select(func.coalesce(func.sum(PayoutRequest.amount), 0.0)).where(
            PayoutRequest.vendor_id == v.id,
            PayoutRequest.status == "PENDING"
        )
        pending_payouts = float((await self.db.execute(q_pending)).scalar() or 0.0)

        return {
            "id": v.id,
            "business_id": v.business_id,
            "company_id": v.company_id,
            "legal_name": v.legal_name,
            "display_name": v.display_name,
            "category": _enum_val(v.category),
            "contact_person": v.contact_person,
            "mobile_number": v.mobile_number,
            "email": v.email,
            "business_address": v.business_address,
            "city": v.city,
            "state": v.state,
            "pincode": v.pincode,
            "gstin": v.gstin,
            "pan": v.pan,
            "bank_account_holder": v.bank_account_holder,
            "bank_account_masked": v.mask_bank_account(),
            "bank_name": v.bank_name,
            "bank_ifsc": v.bank_ifsc,
            "upi_id": v.upi_id,
            "kyc_status": _enum_val(v.kyc_status),
            "kyc_verified_at": v.kyc_verified_at,
            "kyc_verified_by": v.kyc_verified_by,
            "kyc_rejection_reason": v.kyc_rejection_reason,
            "kyc_documents": v.kyc_documents or {},
            "notes": v.notes,
            "is_active": v.is_active,
            "total_paid": round(total_paid, 2),
            "pending_payouts": round(pending_payouts, 2),
            "created_at": v.created_at,
            "updated_at": v.updated_at,
        }

    async def find_duplicate_vendor(
        self,
        company_id: int,
        data: Any,
        exclude_vendor_id: Optional[int] = None,
    ) -> Optional[Dict[str, str]]:
        """Prevent accidental duplicate vendor registration within the same company."""
        stmt = select(Vendor).where(Vendor.company_id == company_id)
        if exclude_vendor_id is not None:
            stmt = stmt.where(Vendor.id != exclude_vendor_id)
        company_vendors = (await self.db.execute(stmt)).scalars().all()

        target_gstin = data.gstin.strip().upper() if getattr(data, "gstin", None) else None
        target_pan = data.pan.strip().upper() if getattr(data, "pan", None) else None
        target_acc = data.bank_account_number.strip() if getattr(data, "bank_account_number", None) else None
        target_name = data.display_name.strip().lower() if getattr(data, "display_name", None) else None

        for existing in company_vendors:
            if target_gstin and existing.gstin and existing.gstin.strip().upper() == target_gstin:
                return {"field": "GSTIN", "value": existing.gstin}
            if target_pan and existing.pan and existing.pan.strip().upper() == target_pan:
                return {"field": "PAN", "value": existing.pan}
            if target_acc and existing.bank_account_number and str(existing.bank_account_number).strip() == target_acc:
                return {"field": "Bank Account Number", "value": existing.mask_bank_account()}
            if target_name and existing.display_name and existing.display_name.strip().lower() == target_name:
                return {"field": "Display Name", "value": existing.display_name}

        return None

    async def create_vendor(self, company_id: int, data: VendorCreateRequest) -> Vendor:
        v = Vendor(
            company_id=company_id,
            legal_name=data.legal_name,
            display_name=data.display_name,
            category=VendorCategory.normalize(data.category),
            contact_person=data.contact_person,
            mobile_number=data.mobile_number,
            email=data.email,
            business_address=data.business_address,
            city=data.city,
            state=data.state,
            pincode=data.pincode,
            gstin=data.gstin,
            pan=data.pan,
            bank_account_holder=data.bank_account_holder,
            bank_account_number=data.bank_account_number,
            bank_name=data.bank_name,
            bank_ifsc=data.bank_ifsc,
            upi_id=data.upi_id,
            kyc_status=VendorKycStatus.PENDING_VERIFICATION if data.gstin or data.pan else VendorKycStatus.DRAFT,
            notes=data.notes,
            is_active=True
        )
        self.db.add(v)
        await self.db.commit()
        await self.db.refresh(v)
        return v

    async def suspend_vendor(
        self,
        vendor_id: int,
        company_id: Optional[int] = None,
        reason: Optional[str] = None,
        suspended_by: Optional[str] = None
    ) -> Optional[Vendor]:
        v = await self.get_vendor_by_id(vendor_id, company_id)
        if not v:
            return None
        v.kyc_status = VendorKycStatus.SUSPENDED
        v.is_active = False
        reasons = [f"Suspended by {suspended_by or 'Manager'} on {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}."]
        if reason:
            reasons.append(f"Reason: {reason}")
        if v.notes:
            reasons.append(v.notes)
        v.notes = "\n".join(reasons)
        await self.db.commit()
        await self.db.refresh(v)
        return v

    async def update_vendor(
        self,
        vendor_id: int,
        data: VendorUpdateRequest,
        company_id: Optional[int] = None
    ) -> Optional[Vendor]:
        v = await self.get_vendor_by_id(vendor_id, company_id)
        if not v:
            return None

        update_dict = data.model_dump(exclude_unset=True)
        for k, val in update_dict.items():
            if k == "category" and val:
                setattr(v, k, VendorCategory.normalize(val))
            elif val is not None:
                setattr(v, k, val)

        await self.db.commit()
        await self.db.refresh(v)
        return v

    async def verify_vendor_kyc(
        self,
        vendor_id: int,
        status: str,
        reviewer: str,
        rejection_reason: Optional[str] = None,
        notes: Optional[str] = None,
        company_id: Optional[int] = None
    ) -> Optional[Vendor]:
        v = await self.get_vendor_by_id(vendor_id, company_id)
        if not v:
            return None

        clean_status = status.upper()
        if clean_status in VendorKycStatus.__members__:
            v.kyc_status = VendorKycStatus(clean_status)
        if clean_status == "VERIFIED":
            v.kyc_verified_at = datetime.now(timezone.utc)
            v.kyc_verified_by = reviewer
            v.kyc_rejection_reason = None
            v.is_active = True
        elif clean_status == "REJECTED":
            v.kyc_rejection_reason = rejection_reason or "KYC documents rejected."
        elif clean_status == "SUSPENDED":
            v.is_active = False

        if notes:
            v.notes = f"{v.notes or ''}\n{notes}".strip()

        await self.db.commit()
        await self.db.refresh(v)
        return v

    # ─── RECONCILIATION ───────────────────────────────────────────────────────

    async def list_reconciliation_records(
        self,
        company_id: Optional[int] = None,
        batch_id: Optional[str] = None,
        match_status: Optional[str] = None
    ) -> List[ReconciliationRecord]:
        conditions = []
        if company_id is not None:
            conditions.append(ReconciliationRecord.company_id == company_id)
        if batch_id:
            conditions.append(ReconciliationRecord.batch_id == batch_id)
        if match_status:
            conditions.append(ReconciliationRecord.match_status == match_status)

        stmt = select(ReconciliationRecord)
        if conditions:
            stmt = stmt.where(and_(*conditions))
        stmt = stmt.order_by(desc(ReconciliationRecord.statement_date))
        return list((await self.db.execute(stmt)).scalars().all())

    async def import_reconciliation_records(
        self,
        company_id: int,
        batch_id: str,
        records: List[Dict[str, Any]],
        user_name: str
    ) -> int:
        """Parse bank statement entries and attempt auto-matching against payment_transactions."""
        imported_count = 0
        for r in records:
            ext_ref = str(r.get("external_reference") or r.get("utr") or r.get("ref_no") or uuid.uuid4().hex[:10])
            amt = float(r.get("amount") or 0.0)
            entry_type = str(r.get("entry_type") or "DEBIT").upper()
            stmt_date_val = r.get("statement_date")
            if isinstance(stmt_date_val, str):
                try:
                    stmt_date = datetime.fromisoformat(stmt_date_val.replace("Z", "+00:00"))
                except Exception:
                    stmt_date = datetime.now(timezone.utc)
            else:
                stmt_date = datetime.now(timezone.utc)

            # Check if matching transaction exists
            match_tx_stmt = select(PaymentTransaction).where(
                PaymentTransaction.company_id == company_id,
                or_(
                    PaymentTransaction.payment_reference == ext_ref,
                    and_(
                        PaymentTransaction.net_amount == amt,
                        PaymentTransaction.reconciliation_status == ReconciliationStatus.UNRECONCILED
                    )
                )
            )
            matched_tx = (await self.db.execute(match_tx_stmt)).scalars().first()

            rec = ReconciliationRecord(
                company_id=company_id,
                batch_id=batch_id,
                external_reference=ext_ref,
                statement_date=stmt_date,
                amount=amt,
                entry_type=entry_type,
                description=r.get("description"),
                matched_transaction_id=matched_tx.id if matched_tx else None,
                match_status=ReconciliationStatus.MATCHED if matched_tx else ReconciliationStatus.UNRECONCILED,
                reconciled_by=user_name if matched_tx else None,
                reconciled_at=datetime.now(timezone.utc) if matched_tx else None
            )
            self.db.add(rec)

            if matched_tx:
                matched_tx.reconciliation_status = ReconciliationStatus.MATCHED

            imported_count += 1

        await self.db.commit()
        return imported_count
