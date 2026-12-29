"""
FleetGuard — Deterministic Trip Settlement Slip & Khata Finalization Service

Computes verified rupee-accurate trip settlements (Driver Cash Advance vs.
Approved Cash Expenses), strictly isolates owner-paid FASTag tolls from driver
cash advance deductions, excludes HELD/REJECTED fuel bills, posts idempotent
Driver Khata settlement records, and formats clean Hindi/Hinglish WhatsApp
settlement slips.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal, Optional

from fastapi import HTTPException, status
from pydantic import BaseModel
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from config import settings
from database import bind_session_tenant
from models.approval_queue import CopilotApprovalQueueItem
from models.driver_wallet import TransactionStatus, TransactionType, WalletTransaction
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from models.payment_domain import (
    AdvanceStatus,
    DriverAdvance,
    PaymentLifecycleStatus,
    PaymentMethod,
    PaymentTransaction,
    PaymentTransactionType,
    ProofVerificationStatus,
    RecipientType,
)
from models.trip_domain import Trip
from models.ulip import FastagTollTransaction

logger = logging.getLogger("fleetguard.services.settlement_slip")

_IST = timezone(timedelta(hours=5, minutes=30))
SettlementDirection = Literal["PAY_DRIVER", "COLLECT_FROM_DRIVER", "SETTLED"]


class TripSettlementBreakdown(BaseModel):
    trip_id: int
    trip_code: str
    vehicle_number: str
    driver_name: str
    driver_phone: Optional[str] = None
    route_label: str
    completed_at: str
    advance_given_inr: int
    approved_diesel_inr: int
    held_diesel_inr: int
    cash_tolls_inr: int
    fastag_tolls_inr: int
    bhatta_inr: int
    other_approved_expenses_inr: int
    total_approved_driver_expenses_inr: int
    net_difference_inr: int
    settlement_direction: SettlementDirection
    net_amount_inr: int


def _to_dec(val: object) -> Decimal:
    if val is None:
        return Decimal("0")
    try:
        d = Decimal(str(val))
        if d.is_nan() or d.is_infinite():
            return Decimal("0")
        return d
    except Exception:
        return Decimal("0")


def _round_inr(val: Decimal) -> int:
    return int(val.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _format_ist_date(dt: Optional[datetime]) -> str:
    base = dt or datetime.now(timezone.utc)
    if base.tzinfo is None:
        base = base.replace(tzinfo=timezone.utc)
    return base.astimezone(_IST).strftime("%d %b %Y")


async def calculate_trip_settlement(
    db: AsyncSession,
    company_id: int,
    trip_id: int,
) -> TripSettlementBreakdown:
    """
    Deterministically calculate Driver Cash Settlement breakdown for `trip_id`
    within `company_id` (PostgreSQL RLS bound).
    """
    await bind_session_tenant(db, company_id)

    trip = (
        await db.execute(
            select(Trip)
            .options(selectinload(Trip.vehicle), selectinload(Trip.driver))
            .where(
                Trip.id == int(trip_id),
                Trip.company_id == company_id,
            )
        )
    ).scalar_one_or_none()
    if trip is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Trip not found.",
        )

    vehicle_number = (
        trip.vehicle.registration_number
        if trip.vehicle and trip.vehicle.registration_number
        else "Unassigned"
    )
    driver_name = (
        trip.driver.name
        if trip.driver and trip.driver.name
        else "Driver"
    )
    driver_phone = trip.driver.phone_number if trip.driver else None
    origin = (trip.origin_location or "Origin").strip()
    dest = (trip.destination_location or "Destination").strip()
    route_label = f"{origin} → {dest}"
    completed_at = _format_ist_date(trip.actual_end_time or trip.updated_at or trip.created_at)
    trip_code = trip.trip_id or f"Trip #{trip.id}"

    # 1. Advances given to driver for this trip
    advance_dec = Decimal("0")
    adv_rows = (
        await db.execute(
            select(DriverAdvance).where(
                DriverAdvance.company_id == company_id,
                DriverAdvance.trip_id == trip.id,
            )
        )
    ).scalars().all()
    for adv in adv_rows:
        if adv.status in (AdvanceStatus.CANCELLED, AdvanceStatus.REJECTED):
            continue
        disbursed = _to_dec(adv.disbursed_amount)
        amt = disbursed if disbursed > 0 else _to_dec(adv.amount)
        advance_dec += amt

    # Also include wallet advances tagged specifically to this trip when present
    wallet_refs = [ref for ref in (trip.trip_id, str(trip.id)) if ref]
    if wallet_refs:
        wallet_rows = (
            await db.execute(
                select(WalletTransaction).where(
                    WalletTransaction.company_id == company_id,
                    WalletTransaction.transaction_type == TransactionType.ADVANCE,
                    WalletTransaction.status.in_(
                        [TransactionStatus.APPROVED, TransactionStatus.COMPLETED]
                    ),
                    WalletTransaction.reference_id.in_(wallet_refs),
                )
            )
        ).scalars().all()
        for w in wallet_rows:
            advance_dec += _to_dec(w.amount)

    # 2. Trip expenses (strictly separate approved vs. held/rejected fuel)
    exp_rows = (
        await db.execute(
            select(Expense).where(
                Expense.company_id == company_id,
                Expense.trip_id == trip.id,
            )
        )
    ).scalars().all()

    approved_diesel_dec = Decimal("0")
    held_diesel_dec = Decimal("0")
    cash_tolls_dec = Decimal("0")
    bhatta_dec = Decimal("0")
    other_dec = Decimal("0")
    rejected_exp_ids: set[str] = set()

    for exp in exp_rows:
        if exp.status == ExpenseStatus.APPROVED:
            amt = (
                _to_dec(exp.approved_amount)
                if exp.approved_amount is not None
                else _to_dec(exp.amount)
            )
            if exp.category == ExpenseCategory.FUEL:
                approved_diesel_dec += amt
            elif exp.category == ExpenseCategory.TOLL:
                cash_tolls_dec += amt
            elif exp.category in (
                ExpenseCategory.ALLOWANCE,
                ExpenseCategory.FOOD_ALLOWANCE,
                ExpenseCategory.SALARY,
                ExpenseCategory.DETENTION,
            ):
                bhatta_dec += amt
            elif exp.category == ExpenseCategory.DRIVER_ADVANCE:
                advance_dec += amt
            else:
                other_dec += amt
        elif exp.status == ExpenseStatus.REJECTED and exp.category == ExpenseCategory.FUEL:
            held_diesel_dec += _to_dec(exp.amount)
            rejected_exp_ids.add(str(exp.id))

    # Also capture HELD/REJECTED fuel receipt bills in copilot_approval_queue
    # (Holding a FUEL_LEAK item sets queue status='REJECTED' without creating an Expense row)
    fuel_q_rows = (
        await db.execute(
            select(CopilotApprovalQueueItem).where(
                CopilotApprovalQueueItem.company_id == company_id,
                CopilotApprovalQueueItem.trip_id == trip.id,
                CopilotApprovalQueueItem.submission_type == "FUEL_RECEIPT",
                CopilotApprovalQueueItem.status.in_(["REJECTED", "HOLD", "HELD"]),
            )
        )
    ).scalars().all()
    for q_row in fuel_q_rows:
        if q_row.committed_entity_id and str(q_row.committed_entity_id) in rejected_exp_ids:
            continue
        payload = q_row.draft_payload or {}
        held_amt = _to_dec(
            payload.get("amount_inr")
            or payload.get("amount")
            or q_row.rupee_impact_inr
            or 0
        )
        if held_amt > 0:
            held_diesel_dec += held_amt

    # 3. Owner FASTag wallet tolls (informational ONLY; never deducted from driver cash)
    fastag_conditions = [FastagTollTransaction.trip_id == trip.id]
    if trip.vehicle_id is not None:
        window_start = (trip.actual_start_time or trip.planned_start_time or trip.created_at)
        window_end = (trip.actual_end_time or datetime.now(timezone.utc))
        if window_start is not None:
            if window_start.tzinfo is None:
                window_start = window_start.replace(tzinfo=timezone.utc)
            if window_end.tzinfo is None:
                window_end = window_end.replace(tzinfo=timezone.utc)
            fastag_conditions.append(
                and_(
                    FastagTollTransaction.trip_id.is_(None),
                    FastagTollTransaction.vehicle_id == trip.vehicle_id,
                    FastagTollTransaction.crossed_at >= window_start - timedelta(hours=1),
                    FastagTollTransaction.crossed_at <= window_end + timedelta(hours=1),
                )
            )

    fastag_rows = (
        await db.execute(
            select(FastagTollTransaction).where(
                FastagTollTransaction.company_id == company_id,
                or_(*fastag_conditions),
            )
        )
    ).scalars().all()

    fastag_dec = Decimal("0")
    for ft in fastag_rows:
        if (ft.reconciliation_status or "").upper() in ("NON_BILLABLE", "DUPLICATE"):
            continue
        fastag_dec += _to_dec(ft.toll_amount_inr)

    advance_given_inr = max(0, _round_inr(advance_dec))
    approved_diesel_inr = max(0, _round_inr(approved_diesel_dec))
    held_diesel_inr = max(0, _round_inr(held_diesel_dec))
    cash_tolls_inr = max(0, _round_inr(cash_tolls_dec))
    fastag_tolls_inr = max(0, _round_inr(fastag_dec))
    bhatta_inr = max(0, _round_inr(bhatta_dec))
    other_approved_expenses_inr = max(0, _round_inr(other_dec))

    total_approved_driver_expenses_inr = (
        approved_diesel_inr
        + cash_tolls_inr
        + bhatta_inr
        + other_approved_expenses_inr
    )
    net_difference_inr = total_approved_driver_expenses_inr - advance_given_inr

    if net_difference_inr > 0:
        settlement_direction: SettlementDirection = "PAY_DRIVER"
    elif net_difference_inr < 0:
        settlement_direction = "COLLECT_FROM_DRIVER"
    else:
        settlement_direction = "SETTLED"

    return TripSettlementBreakdown(
        trip_id=trip.id,
        trip_code=trip_code,
        vehicle_number=vehicle_number,
        driver_name=driver_name,
        driver_phone=driver_phone,
        route_label=route_label,
        completed_at=completed_at,
        advance_given_inr=advance_given_inr,
        approved_diesel_inr=approved_diesel_inr,
        held_diesel_inr=held_diesel_inr,
        cash_tolls_inr=cash_tolls_inr,
        fastag_tolls_inr=fastag_tolls_inr,
        bhatta_inr=bhatta_inr,
        other_approved_expenses_inr=other_approved_expenses_inr,
        total_approved_driver_expenses_inr=total_approved_driver_expenses_inr,
        net_difference_inr=net_difference_inr,
        settlement_direction=settlement_direction,
        net_amount_inr=abs(net_difference_inr),
    )


def format_whatsapp_settlement_slip(
    breakdown: TripSettlementBreakdown,
    locale: Optional[str] = None,
) -> str:
    """
    Format a deterministic, scannable WhatsApp Hindi/Hinglish Trip Settlement Slip.
    Omits `Other Kharcha` when 0 and `Hold Kiya Gaya Diesel Bill` when 0.
    """
    effective_locale = (locale or settings.SETTLEMENT_SLIP_LOCALE or "hinglish").strip().lower()

    if effective_locale == "hindi":
        if breakdown.settlement_direction == "PAY_DRIVER":
            direction_line = f"ड्राइवर को देना है (Net Payable): ₹{breakdown.net_amount_inr:,}"
        elif breakdown.settlement_direction == "COLLECT_FROM_DRIVER":
            direction_line = f"ड्राइवर से लेना है (Balance Bacha): ₹{breakdown.net_amount_inr:,}"
        else:
            direction_line = "हिसाब बराबर (Settled): ₹0"

        lines = [
            f"🧾 *ट्रिप हिसाब स्लिप — {breakdown.trip_code}*",
            f"🚛 *गाड़ी:* {breakdown.vehicle_number} | *ड्राइवर:* {breakdown.driver_name}",
            f"📍 *रूट:* {breakdown.route_label} ({breakdown.completed_at})",
            "",
            "*कैश हिसाब:*",
            f"• एडवांस दिया: ₹{breakdown.advance_given_inr:,}",
            f"• अप्रूव्ड डीज़ल: ₹{breakdown.approved_diesel_inr:,}",
            f"• कैश टोल: ₹{breakdown.cash_tolls_inr:,}",
            f"• भत्ता: ₹{breakdown.bhatta_inr:,}",
        ]
        if breakdown.other_approved_expenses_inr > 0:
            lines.append(f"• अन्य खर्च: ₹{breakdown.other_approved_expenses_inr:,}")
        lines.extend(
            [
                f"• कुल अप्रूव्ड खर्च: ₹{breakdown.total_approved_driver_expenses_inr:,}",
                "────────────────────",
                f"✅ *{direction_line}*",
            ]
        )
        if breakdown.fastag_tolls_inr > 0 or breakdown.held_diesel_inr > 0:
            lines.append("")
        if breakdown.fastag_tolls_inr > 0:
            lines.append(f"ℹ️ _FASTag टोल (मालिक वॉलेट): ₹{breakdown.fastag_tolls_inr:,}_")
        if breakdown.held_diesel_inr > 0:
            lines.append(
                f"⚠️ _होल्ड किया गया डीज़ल बिल: ₹{breakdown.held_diesel_inr:,} (शामिल नहीं है)_"
            )
        lines.append("— _FleetGuard Verified Settlement_")
        return "\n".join(lines)

    # Default: clean Hinglish
    if breakdown.settlement_direction == "PAY_DRIVER":
        direction_line = f"Driver ko Dena Hai (Net Payable): ₹{breakdown.net_amount_inr:,}"
    elif breakdown.settlement_direction == "COLLECT_FROM_DRIVER":
        direction_line = f"Driver se Lena Hai (Balance Bacha): ₹{breakdown.net_amount_inr:,}"
    else:
        direction_line = "Hisaab Barabar (Settled): ₹0"

    lines = [
        f"🧾 *TRIP HISAAB SLIP — {breakdown.trip_code}*",
        f"🚛 *Gaadi:* {breakdown.vehicle_number} | *Driver:* {breakdown.driver_name}",
        f"📍 *Route:* {breakdown.route_label} ({breakdown.completed_at})",
        "",
        "*Cash Hisaab:*",
        f"• Advance Diya: ₹{breakdown.advance_given_inr:,}",
        f"• Approved Diesel: ₹{breakdown.approved_diesel_inr:,}",
        f"• Cash Toll: ₹{breakdown.cash_tolls_inr:,}",
        f"• Bhatta: ₹{breakdown.bhatta_inr:,}",
    ]
    if breakdown.other_approved_expenses_inr > 0:
        lines.append(f"• Other Kharcha: ₹{breakdown.other_approved_expenses_inr:,}")
    lines.extend(
        [
            f"• Total Approved Kharcha: ₹{breakdown.total_approved_driver_expenses_inr:,}",
            "────────────────────",
            f"✅ *{direction_line}*",
        ]
    )
    if breakdown.fastag_tolls_inr > 0 or breakdown.held_diesel_inr > 0:
        lines.append("")
    if breakdown.fastag_tolls_inr > 0:
        lines.append(f"ℹ️ _FASTag Toll (Malik Wallet): ₹{breakdown.fastag_tolls_inr:,}_")
    if breakdown.held_diesel_inr > 0:
        lines.append(
            f"⚠️ _Hold Kiya Gaya Diesel Bill: ₹{breakdown.held_diesel_inr:,} (included nahi hai)_"
        )
    lines.append("— _FleetGuard Verified Settlement_")
    return "\n".join(lines)


async def finalize_trip_khata_settlement(
    db: AsyncSession,
    company_id: int,
    trip_id: int,
    *,
    reviewer_label: str = "owner_app",
) -> TripSettlementBreakdown:
    """
    Idempotently record the authoritative Driver Khata settlement transaction
    and mark trip advances settled when a SETTLEMENT_READY item is approved.
    """
    await bind_session_tenant(db, company_id)
    breakdown = await calculate_trip_settlement(db, company_id, trip_id)

    settlement_ref = f"trip_settlement:{trip_id}"
    existing_txn = (
        await db.execute(
            select(PaymentTransaction).where(
                PaymentTransaction.company_id == company_id,
                PaymentTransaction.trip_id == trip_id,
                PaymentTransaction.transaction_type == PaymentTransactionType.DRIVER_SETTLEMENT,
                PaymentTransaction.payment_reference == settlement_ref,
            )
        )
    ).scalar_one_or_none()
    if existing_txn is not None:
        return breakdown

    trip = (
        await db.execute(
            select(Trip).where(
                Trip.id == trip_id,
                Trip.company_id == company_id,
            )
        )
    ).scalar_one_or_none()
    if trip is None:
        return breakdown

    now = datetime.now(timezone.utc)
    actor = (reviewer_label or "owner_app")[:100]

    txn = PaymentTransaction(
        business_id=f"txn_{uuid.uuid4().hex[:12]}",
        company_id=company_id,
        transaction_type=PaymentTransactionType.DRIVER_SETTLEMENT,
        recipient_type=RecipientType.DRIVER,
        recipient_name=breakdown.driver_name[:200],
        recipient_id=trip.driver_id,
        driver_id=trip.driver_id,
        vehicle_id=trip.vehicle_id,
        trip_id=trip.id,
        gross_amount=float(breakdown.total_approved_driver_expenses_inr),
        deductions=float(breakdown.advance_given_inr),
        adjustments=0.0,
        net_amount=float(breakdown.net_difference_inr),
        currency="INR",
        payment_method=PaymentMethod.CASH,
        payment_reference=settlement_ref,
        method_details={
            "settlement_direction": breakdown.settlement_direction,
            "net_amount_inr": breakdown.net_amount_inr,
            "approved_diesel_inr": breakdown.approved_diesel_inr,
            "held_diesel_inr": breakdown.held_diesel_inr,
            "cash_tolls_inr": breakdown.cash_tolls_inr,
            "fastag_tolls_inr": breakdown.fastag_tolls_inr,
            "bhatta_inr": breakdown.bhatta_inr,
        },
        status=PaymentLifecycleStatus.COMPLETED,
        proof_status=ProofVerificationStatus.NOT_REQUIRED,
        transaction_date=now,
        initiated_by=actor,
        approved_by=actor,
        approved_at=now,
        executed_at=now,
        remarks=(
            f"Trip {breakdown.trip_code} settlement "
            f"({breakdown.settlement_direction}: ₹{breakdown.net_amount_inr:,})"
        ),
    )
    db.add(txn)

    # Settle open trip advances cleanly
    adv_rows = (
        await db.execute(
            select(DriverAdvance).where(
                DriverAdvance.company_id == company_id,
                DriverAdvance.trip_id == trip.id,
                DriverAdvance.status.in_(
                    [
                        AdvanceStatus.PENDING,
                        AdvanceStatus.APPROVED,
                        AdvanceStatus.DISBURSED,
                        AdvanceStatus.PARTIALLY_SETTLED,
                    ]
                ),
            )
        )
    ).scalars().all()
    for adv in adv_rows:
        disbursed = _to_dec(adv.disbursed_amount)
        settled_val = float(disbursed if disbursed > 0 else _to_dec(adv.amount))
        adv.settled_amount = settled_val
        adv.remaining_balance = 0.0
        adv.status = AdvanceStatus.SETTLED
        adv.settled_at = now

    await db.flush()
    return breakdown
