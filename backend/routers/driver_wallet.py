"""
FleetGuard — Driver Wallet Router
"""

import logging
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.driver_wallet import WalletTransaction, TransactionType, TransactionStatus
from models.driver_domain import Driver
from models.payment_domain import DriverAdvance, PayoutRequest, PaymentTransaction, RecipientType, PaymentMethod, AdvanceStatus
from routers.driver_mobile import get_current_driver

logger = logging.getLogger("fleetguard.wallet")

router = APIRouter(prefix="/api/v1/driver-app", tags=["Driver Wallet"])


class TransactionResponse(BaseModel):
    id: int
    driver_id: int
    transaction_type: str
    amount: float
    status: str
    description: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


class WalletSummaryResponse(BaseModel):
    balance: float
    total_salary: float
    total_advances: float
    total_incentives: float
    pending_payments: float
    active_advance_balance: float = 0.0
    total_settled_expenses: float = 0.0
    recent_transactions: List[TransactionResponse]


class AdvanceRequest(BaseModel):
    amount: float = Field(..., gt=0, le=1_000_000, description="Advance amount requested must be positive")
    reason: Optional[str] = Field(None, max_length=500)


@router.get("/wallet", response_model=WalletSummaryResponse)
async def get_driver_wallet(
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """Get driver wallet balance, summary, and recent transactions."""
    driver_id = driver.id
    result = await db.execute(
        select(WalletTransaction)
        .where(
            WalletTransaction.driver_id == driver_id,
            WalletTransaction.company_id == driver.company_id,
        )
        .order_by(desc(WalletTransaction.created_at))
    )
    txs = result.scalars().all()

    # Query authoritative DriverAdvance records scoped to active company
    adv_result = await db.execute(
        select(DriverAdvance)
        .where(
            DriverAdvance.driver_id == driver_id,
            DriverAdvance.company_id == driver.company_id,
        )
        .order_by(desc(DriverAdvance.created_at))
    )
    advances = adv_result.scalars().all()

    total_salary = sum(t.amount for t in txs if t.transaction_type == TransactionType.SALARY and t.status == TransactionStatus.COMPLETED)
    legacy_advances = sum(t.amount for t in txs if t.transaction_type == TransactionType.ADVANCE and t.status == TransactionStatus.APPROVED)
    real_advances = sum(float(a.disbursed_amount or a.amount) for a in advances)
    total_advances = max(legacy_advances, real_advances)

    active_adv_balance = sum(float(a.remaining_balance) for a in advances if a.status in [AdvanceStatus.DISBURSED, AdvanceStatus.PARTIALLY_SETTLED])
    total_settled_exp = sum(float(a.settled_amount) for a in advances)

    total_incentives = sum(t.amount for t in txs if t.transaction_type == TransactionType.INCENTIVE and t.status == TransactionStatus.COMPLETED)
    pending_payments = sum(t.amount for t in txs if t.status == TransactionStatus.PENDING)

    balance = total_salary + total_incentives - total_advances

    recent = [
        TransactionResponse(
            id=t.id,
            driver_id=t.driver_id,
            transaction_type=t.transaction_type.value,
            amount=t.amount,
            status=t.status.value,
            description=t.description,
            created_at=t.created_at,
        )
        for t in txs[:20]
    ]

    # Also prepend any real authoritative advances if missing from legacy
    for a in advances[:5]:
        if not any(r.description and a.business_id in r.description for r in recent):
            recent.insert(0, TransactionResponse(
                id=a.id + 100000,
                driver_id=a.driver_id,
                transaction_type="ADVANCE",
                amount=float(a.amount),
                status=str(a.status.value),
                description=f"Advance #{a.business_id}: {a.purpose.value}",
                created_at=a.created_at,
            ))

    # Empty state logic uses actual calculated zeros
    if not txs and not advances:
        balance = 0.0

    return WalletSummaryResponse(
        balance=balance,
        total_salary=total_salary,
        total_advances=total_advances,
        total_incentives=total_incentives,
        pending_payments=pending_payments,
        active_advance_balance=active_adv_balance,
        total_settled_expenses=total_settled_exp,
        recent_transactions=recent[:20],
    )


@router.post("/wallet/advance-request", response_model=TransactionResponse, status_code=status.HTTP_201_CREATED)
async def request_advance(
    payload: AdvanceRequest,
    driver: Driver = Depends(get_current_driver),
    db: AsyncSession = Depends(get_db),
):
    """Submit salary advance request into both driver wallet and fleet approval queue."""
    if payload.amount <= 0:
        raise HTTPException(status_code=400, detail="Advance request amount must be greater than zero.")
    
    # 1. Driver local wallet transaction
    tx = WalletTransaction(
        driver_id=driver.id,
        company_id=driver.company_id,
        transaction_type=TransactionType.ADVANCE,
        amount=payload.amount,
        status=TransactionStatus.PENDING,
        description=payload.reason or "Salary advance request",
    )
    db.add(tx)

    # 2. Centralized Fleet Approval Queue Payout Request
    if driver.company_id:
        payout_req = PayoutRequest(
            company_id=driver.company_id,
            request_type="DRIVER_ADVANCE",
            recipient_type=RecipientType.DRIVER,
            recipient_name=driver.name or f"Driver #{driver.id}",
            recipient_id=driver.id,
            driver_id=driver.id,
            amount=payload.amount,
            proposed_payment_method=PaymentMethod.CASH,
            priority="NORMAL",
            status="PENDING",
            requested_by=driver.name or f"Driver #{driver.id}",
            reviewer_remarks=payload.reason or "Requested via Driver App"
        )
        db.add(payout_req)

    from services.audit_service import record_driver_audit_event
    await record_driver_audit_event(
        db, driver=driver, action="DRIVER_ADVANCE_REQUESTED", category="FINANCIAL",
        resource_type="DRIVER_ADVANCE", resource_id=str(tx.id),
        new_value={"amount": float(payload.amount), "reason": payload.reason},
    )
    await db.commit()
    await db.refresh(tx)

    logger.info(f"Driver #{driver.id} requested advance of ₹{payload.amount} (synced to fleet approvals)")

    return TransactionResponse(
        id=tx.id,
        driver_id=tx.driver_id,
        transaction_type=tx.transaction_type.value,
        amount=tx.amount,
        status=tx.status.value,
        description=tx.description,
        created_at=tx.created_at,
    )
