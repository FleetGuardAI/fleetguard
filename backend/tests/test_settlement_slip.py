"""
Tests for Deterministic Trip Settlement Slip & WhatsApp Delivery Flow:
1. Payable to Driver (PAY_DRIVER): Advance 5,000, Approved 6,500 -> Driver ko Dena Hai: ₹1,500.
2. Collect from Driver (COLLECT_FROM_DRIVER): Advance 10,000, Approved 7,900 -> Driver se Lena Hai: ₹2,100.
3. Held Fuel Leak Excluded: HELD ₹2,000 fuel bill excluded from approved_diesel_inr and shown in Hold Kiya Gaya note (omitted when 0).
4. FASTag Isolation: Owner-paid FASTag toll shown in informational line and NOT deducted from driver cash advance.
5. End-to-End Trigger (Both Paths): Approving SETTLEMENT_READY via owner_today AND whatsapp_webhook triggers send_settlement_slip once; ALREADY_RESOLVED / HOLD does NOT send a slip; Driver Khata PaymentTransaction is posted idempotently.
6. Cross-Tenant RLS Isolation: Owner B cannot fetch GET /api/v1/owner/trips/{Owner_A_trip_id}/settlement-slip (404).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import database
from config import settings
from models.approval_queue import CopilotApprovalQueueItem
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.driver_domain import Driver, DriverStatus
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from models.payment_domain import (
    AdvanceStatus,
    DriverAdvance,
    PaymentMethod,
    PaymentTransaction,
    PaymentTransactionType,
)
from models.proof_of_delivery import ProofOfDelivery
from models.trip_domain import Trip, TripStatus
from models.ulip import FastagTollTransaction
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from services.settlement_slip_service import (
    calculate_trip_settlement,
    format_whatsapp_settlement_slip,
)
from services.whatsapp_service import WhatsAppService
from utils.security import create_access_token, hash_password


def _sign_body(raw_body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _meta_button_webhook_payload(*, wamid: str, from_phone: str, payload_str: str) -> dict:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "100000000001",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {"phone_number_id": "1234567890"},
                            "messages": [
                                {
                                    "from": from_phone,
                                    "id": wamid,
                                    "timestamp": "1767000000",
                                    "type": "interactive",
                                    "interactive": {
                                        "type": "button_reply",
                                        "button_reply": {"id": payload_str, "title": "Approve"},
                                    },
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }


async def _seed_tenant(db_session, *, suffix: str, phone_str: str):
    now = datetime.now(timezone.utc)
    comp = Company(
        company_name=f"Slip Fleet {suffix}",
        owner_name=f"Owner {suffix}",
        mobile_number=phone_str,
        email=f"slip_{suffix}_{uuid.uuid4().hex[:6]}@slip.test",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()

    owner = User(
        company_id=comp.id,
        full_name=f"Owner {suffix}",
        mobile_number=phone_str,
        email=f"slip_owner_{suffix}_{uuid.uuid4().hex[:6]}@slip.test",
        password_hash=hash_password("Pass123!"),
        role=UserRole.COMPANY_ADMIN,
        user_type="OWNER",
        allowed_platforms=["OWNER_WEB", "OWNER_APP"],
        is_active=True,
    )
    drv_user = User(
        company_id=comp.id,
        full_name=f"Drv {suffix}",
        mobile_number=f"+9191{uuid.uuid4().int % 100000000:08d}",
        email=f"slip_drv_{suffix}_{uuid.uuid4().hex[:6]}@slip.test",
        password_hash=hash_password("Pass123!"),
        role=UserRole.DRIVER,
        user_type="DRIVER",
        allowed_platforms=["DRIVER_APP"],
        is_active=True,
    )
    db_session.add_all([owner, drv_user])
    await db_session.flush()

    jti = f"jti_{uuid.uuid4().hex}"
    db_session.add(
        AuthSession(
            user_id=owner.id,
            company_id=comp.id,
            session_jti=jti,
            expires_at=now + timedelta(hours=2),
        )
    )

    driver = Driver(
        company_id=comp.id,
        user_id=drv_user.id,
        name=f"Ramesh {suffix}",
        phone_number=f"+9193{uuid.uuid4().int % 100000000:08d}",
        status=DriverStatus.ACTIVE,
    )
    vehicle = Vehicle(
        company_id=comp.id,
        registration_number=f"HR55 AB {uuid.uuid4().int % 9000 + 1000}",
        make="Tata",
        model="Prima",
        status=VehicleStatus.ACTIVE,
        tank_capacity=400.0,
    )
    db_session.add_all([driver, vehicle])
    await db_session.flush()

    token = create_access_token(
        {
            "sub": str(owner.id),
            "company_id": comp.id,
            "role": UserRole.COMPANY_ADMIN.value,
            "jti": jti,
            "type": "access",
        }
    )
    await db_session.commit()
    return {
        "company": comp,
        "owner": owner,
        "driver": driver,
        "vehicle": vehicle,
        "headers": {"Authorization": f"Bearer {token}"},
    }


async def _create_completed_trip(
    db_session,
    *,
    company_id: int,
    vehicle_id: int,
    driver_id: int,
    trip_code: str = "Trip #409",
) -> Trip:
    now = datetime.now(timezone.utc)
    trip = Trip(
        company_id=company_id,
        vehicle_id=vehicle_id,
        driver_id=driver_id,
        trip_id=trip_code,
        origin_location="Dehradun",
        destination_location="Delhi",
        planned_start_time=now - timedelta(hours=10),
        actual_start_time=now - timedelta(hours=10),
        actual_end_time=now - timedelta(hours=1),
        status=TripStatus.COMPLETED,
    )
    db_session.add(trip)
    await db_session.flush()
    return trip


def _add_expense(
    db_session,
    *,
    company_id: int,
    trip_id: int,
    driver_id: int,
    vehicle_id: int,
    category: ExpenseCategory,
    amount: float,
    status: ExpenseStatus = ExpenseStatus.APPROVED,
):
    now = datetime.now(timezone.utc)
    db_session.add(
        Expense(
            company_id=company_id,
            trip_id=trip_id,
            driver_id=driver_id,
            vehicle_id=vehicle_id,
            category=category,
            amount=amount,
            approved_amount=amount if status == ExpenseStatus.APPROVED else None,
            status=status,
            expense_date=now - timedelta(hours=2),
            business_id=f"exp_{uuid.uuid4().hex[:12]}",
            origin_id=f"orig_{uuid.uuid4().hex[:8]}",
        )
    )


def _add_advance(
    db_session,
    *,
    company_id: int,
    trip_id: int,
    driver_id: int,
    vehicle_id: int,
    amount: float,
):
    db_session.add(
        DriverAdvance(
            company_id=company_id,
            driver_id=driver_id,
            vehicle_id=vehicle_id,
            trip_id=trip_id,
            amount=amount,
            disbursed_amount=amount,
            remaining_balance=amount,
            payment_method=PaymentMethod.CASH,
            status=AdvanceStatus.DISBURSED,
            issued_by="owner",
        )
    )


@pytest.mark.asyncio
async def test_pay_driver_settlement_calculation_and_slip(db_session):
    """Test 1: Advance ₹5,000, Approved Diesel ₹4,500 + Bhatta ₹1,500 + Cash Toll ₹500 = ₹6,500 -> Driver ko Dena Hai: ₹1,500."""
    t = await _seed_tenant(db_session, suffix="pay", phone_str="+919876543101")
    cid = t["company"].id
    trip = await _create_completed_trip(
        db_session,
        company_id=cid,
        vehicle_id=t["vehicle"].id,
        driver_id=t["driver"].id,
        trip_code="Trip #501",
    )
    _add_advance(
        db_session,
        company_id=cid,
        trip_id=trip.id,
        driver_id=t["driver"].id,
        vehicle_id=t["vehicle"].id,
        amount=5000.0,
    )
    _add_expense(
        db_session,
        company_id=cid,
        trip_id=trip.id,
        driver_id=t["driver"].id,
        vehicle_id=t["vehicle"].id,
        category=ExpenseCategory.FUEL,
        amount=4500.0,
    )
    _add_expense(
        db_session,
        company_id=cid,
        trip_id=trip.id,
        driver_id=t["driver"].id,
        vehicle_id=t["vehicle"].id,
        category=ExpenseCategory.ALLOWANCE,
        amount=1500.0,
    )
    _add_expense(
        db_session,
        company_id=cid,
        trip_id=trip.id,
        driver_id=t["driver"].id,
        vehicle_id=t["vehicle"].id,
        category=ExpenseCategory.TOLL,
        amount=500.0,
    )
    await db_session.commit()

    breakdown = await calculate_trip_settlement(db_session, cid, trip.id)
    assert breakdown.advance_given_inr == 5000
    assert breakdown.approved_diesel_inr == 4500
    assert breakdown.bhatta_inr == 1500
    assert breakdown.cash_tolls_inr == 500
    assert breakdown.total_approved_driver_expenses_inr == 6500
    assert breakdown.settlement_direction == "PAY_DRIVER"
    assert breakdown.net_amount_inr == 1500
    assert breakdown.held_diesel_inr == 0
    assert breakdown.other_approved_expenses_inr == 0

    slip = format_whatsapp_settlement_slip(breakdown, locale="hinglish")
    assert "Driver ko Dena Hai (Net Payable): ₹1,500" in slip
    assert "Advance Diya: ₹5,000" in slip
    assert "Total Approved Kharcha: ₹6,500" in slip
    assert "Other Kharcha" not in slip
    assert "Hold Kiya Gaya" not in slip


@pytest.mark.asyncio
async def test_collect_from_driver_settlement_calculation(db_session):
    """Test 2: Advance ₹10,000, Approved Expenses ₹7,900 -> Driver se Lena Hai: ₹2,100."""
    t = await _seed_tenant(db_session, suffix="col", phone_str="+919876543102")
    cid = t["company"].id
    trip = await _create_completed_trip(
        db_session,
        company_id=cid,
        vehicle_id=t["vehicle"].id,
        driver_id=t["driver"].id,
        trip_code="Trip #409",
    )
    _add_advance(
        db_session,
        company_id=cid,
        trip_id=trip.id,
        driver_id=t["driver"].id,
        vehicle_id=t["vehicle"].id,
        amount=10000.0,
    )
    _add_expense(
        db_session,
        company_id=cid,
        trip_id=trip.id,
        driver_id=t["driver"].id,
        vehicle_id=t["vehicle"].id,
        category=ExpenseCategory.FUEL,
        amount=6000.0,
    )
    _add_expense(
        db_session,
        company_id=cid,
        trip_id=trip.id,
        driver_id=t["driver"].id,
        vehicle_id=t["vehicle"].id,
        category=ExpenseCategory.TOLL,
        amount=400.0,
    )
    _add_expense(
        db_session,
        company_id=cid,
        trip_id=trip.id,
        driver_id=t["driver"].id,
        vehicle_id=t["vehicle"].id,
        category=ExpenseCategory.ALLOWANCE,
        amount=1500.0,
    )
    await db_session.commit()

    breakdown = await calculate_trip_settlement(db_session, cid, trip.id)
    assert breakdown.total_approved_driver_expenses_inr == 7900
    assert breakdown.advance_given_inr == 10000
    assert breakdown.settlement_direction == "COLLECT_FROM_DRIVER"
    assert breakdown.net_amount_inr == 2100

    slip = format_whatsapp_settlement_slip(breakdown, locale="hinglish")
    assert "Driver se Lena Hai (Balance Bacha): ₹2,100" in slip


@pytest.mark.asyncio
async def test_held_fuel_leak_excluded_and_noted(db_session):
    """Test 3: HELD ₹2,000 fuel bill on the trip is excluded from approved_diesel_inr and noted in Hold Kiya Gaya line."""
    t = await _seed_tenant(db_session, suffix="held", phone_str="+919876543103")
    cid = t["company"].id
    trip = await _create_completed_trip(
        db_session,
        company_id=cid,
        vehicle_id=t["vehicle"].id,
        driver_id=t["driver"].id,
        trip_code="Trip #410",
    )
    _add_advance(
        db_session,
        company_id=cid,
        trip_id=trip.id,
        driver_id=t["driver"].id,
        vehicle_id=t["vehicle"].id,
        amount=8000.0,
    )
    _add_expense(
        db_session,
        company_id=cid,
        trip_id=trip.id,
        driver_id=t["driver"].id,
        vehicle_id=t["vehicle"].id,
        category=ExpenseCategory.FUEL,
        amount=5000.0,
        status=ExpenseStatus.APPROVED,
    )
    # Held FUEL_LEAK bill in copilot_approval_queue (rejected by owner)
    db_session.add(
        CopilotApprovalQueueItem(
            company_id=cid,
            submission_type="FUEL_RECEIPT",
            status="REJECTED",
            driver_id=t["driver"].id,
            vehicle_id=t["vehicle"].id,
            trip_id=trip.id,
            source_channel="DRIVER_APP_CAMERA",
            draft_payload={"amount_inr": 2000, "card_type": "FUEL_LEAK"},
            rupee_impact_inr=2000,
            idempotency_key=f"held-fuel-{uuid.uuid4().hex}",
        )
    )
    await db_session.commit()

    breakdown = await calculate_trip_settlement(db_session, cid, trip.id)
    assert breakdown.approved_diesel_inr == 5000
    assert breakdown.held_diesel_inr == 2000
    assert breakdown.total_approved_driver_expenses_inr == 5000
    assert breakdown.settlement_direction == "COLLECT_FROM_DRIVER"
    assert breakdown.net_amount_inr == 3000

    slip = format_whatsapp_settlement_slip(breakdown)
    assert "Approved Diesel: ₹5,000" in slip
    assert "Hold Kiya Gaya Diesel Bill: ₹2,000 (included nahi hai)" in slip


@pytest.mark.asyncio
async def test_fastag_isolation_not_deducted_from_driver_cash(db_session):
    """Test 4: Owner FASTag toll appears in informational Malik Wallet line and does NOT alter driver cash settlement."""
    t = await _seed_tenant(db_session, suffix="ft", phone_str="+919876543104")
    cid = t["company"].id
    trip = await _create_completed_trip(
        db_session,
        company_id=cid,
        vehicle_id=t["vehicle"].id,
        driver_id=t["driver"].id,
        trip_code="Trip #411",
    )
    _add_advance(
        db_session,
        company_id=cid,
        trip_id=trip.id,
        driver_id=t["driver"].id,
        vehicle_id=t["vehicle"].id,
        amount=10000.0,
    )
    _add_expense(
        db_session,
        company_id=cid,
        trip_id=trip.id,
        driver_id=t["driver"].id,
        vehicle_id=t["vehicle"].id,
        category=ExpenseCategory.FUEL,
        amount=6000.0,
    )
    _add_expense(
        db_session,
        company_id=cid,
        trip_id=trip.id,
        driver_id=t["driver"].id,
        vehicle_id=t["vehicle"].id,
        category=ExpenseCategory.TOLL,
        amount=400.0,
    )
    _add_expense(
        db_session,
        company_id=cid,
        trip_id=trip.id,
        driver_id=t["driver"].id,
        vehicle_id=t["vehicle"].id,
        category=ExpenseCategory.ALLOWANCE,
        amount=1500.0,
    )
    db_session.add(
        FastagTollTransaction(
            company_id=cid,
            vehicle_id=t["vehicle"].id,
            trip_id=trip.id,
            plaza_code="KHERKI01",
            plaza_name="Kherki Daula Plaza",
            toll_amount_inr=1150.0,
            crossed_at=datetime.now(timezone.utc) - timedelta(hours=3),
            external_txn_id=f"ft_{uuid.uuid4().hex[:12]}",
            reconciliation_status="MATCHED",
        )
    )
    await db_session.commit()

    breakdown = await calculate_trip_settlement(db_session, cid, trip.id)
    assert breakdown.fastag_tolls_inr == 1150
    assert breakdown.cash_tolls_inr == 400
    # FASTag must NOT reduce or inflate total_approved_driver_expenses_inr or advance
    assert breakdown.total_approved_driver_expenses_inr == 7900
    assert breakdown.net_amount_inr == 2100

    slip = format_whatsapp_settlement_slip(breakdown)
    assert "FASTag Toll (Malik Wallet): ₹1,150" in slip
    assert "Driver se Lena Hai (Balance Bacha): ₹2,100" in slip


@pytest.mark.asyncio
async def test_e2e_settlement_slip_triggers_once_via_owner_app_and_webhook(
    client, db_session, monkeypatch
):
    """Test 5: Approving SETTLEMENT_READY triggers send_settlement_slip once on both owner_app & webhook; ALREADY_RESOLVED and HOLD send zero slips."""
    monkeypatch.setattr(settings, "WHATSAPP_ENABLED", True)
    monkeypatch.setattr(settings, "WHATSAPP_APP_SECRET", "slip_secret_key")

    @asynccontextmanager
    async def _test_session_factory():
        async with AsyncSession(
            bind=db_session.bind,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        ) as session:
            yield session

    monkeypatch.setattr(database, "async_session_factory", _test_session_factory)

    send_slip_mock = AsyncMock(return_value="wamid.slip.sent")
    send_text_mock = AsyncMock(return_value="wamid.text.sent")
    monkeypatch.setattr(WhatsAppService, "send_settlement_slip", send_slip_mock)
    monkeypatch.setattr(WhatsAppService, "send_text_confirmation", send_text_mock)

    t = await _seed_tenant(db_session, suffix="e2e", phone_str="+919876543105")
    cid = t["company"].id

    # Trip 1: Approved via owner_app (synthetic settlement:{trip_id})
    trip1 = await _create_completed_trip(
        db_session,
        company_id=cid,
        vehicle_id=t["vehicle"].id,
        driver_id=t["driver"].id,
        trip_code="Trip #601",
    )
    db_session.add(
        ProofOfDelivery(
            trip_id=trip1.id,
            driver_id=t["driver"].id,
            company_id=cid,
            photos=[],
        )
    )
    _add_advance(
        db_session,
        company_id=cid,
        trip_id=trip1.id,
        driver_id=t["driver"].id,
        vehicle_id=t["vehicle"].id,
        amount=5000.0,
    )
    _add_expense(
        db_session,
        company_id=cid,
        trip_id=trip1.id,
        driver_id=t["driver"].id,
        vehicle_id=t["vehicle"].id,
        category=ExpenseCategory.FUEL,
        amount=6200.0,
    )

    # Trip 2: Approved via WhatsApp webhook (POD_UPLOAD queue item)
    trip2 = await _create_completed_trip(
        db_session,
        company_id=cid,
        vehicle_id=t["vehicle"].id,
        driver_id=t["driver"].id,
        trip_code="Trip #602",
    )
    _add_advance(
        db_session,
        company_id=cid,
        trip_id=trip2.id,
        driver_id=t["driver"].id,
        vehicle_id=t["vehicle"].id,
        amount=10000.0,
    )
    _add_expense(
        db_session,
        company_id=cid,
        trip_id=trip2.id,
        driver_id=t["driver"].id,
        vehicle_id=t["vehicle"].id,
        category=ExpenseCategory.FUEL,
        amount=7000.0,
    )
    q_approve_id = uuid.uuid4()
    db_session.add(
        CopilotApprovalQueueItem(
            id=q_approve_id,
            company_id=cid,
            submission_type="POD_UPLOAD",
            status="PENDING",
            driver_id=t["driver"].id,
            vehicle_id=t["vehicle"].id,
            trip_id=trip2.id,
            source_channel="DRIVER_APP_CAMERA",
            draft_payload={"card_type": "SETTLEMENT_READY", "remarks": "Delivered"},
            rupee_impact_inr=3000,
            idempotency_key=f"pod-wa-{uuid.uuid4().hex}",
        )
    )

    # Trip 3: HOLD must NOT trigger a settlement slip
    trip3 = await _create_completed_trip(
        db_session,
        company_id=cid,
        vehicle_id=t["vehicle"].id,
        driver_id=t["driver"].id,
        trip_code="Trip #603",
    )
    q_hold_id = uuid.uuid4()
    db_session.add(
        CopilotApprovalQueueItem(
            id=q_hold_id,
            company_id=cid,
            submission_type="POD_UPLOAD",
            status="PENDING",
            driver_id=t["driver"].id,
            vehicle_id=t["vehicle"].id,
            trip_id=trip3.id,
            source_channel="DRIVER_APP_CAMERA",
            draft_payload={"card_type": "SETTLEMENT_READY"},
            rupee_impact_inr=1200,
            idempotency_key=f"pod-hold-{uuid.uuid4().hex}",
        )
    )
    await db_session.commit()
    trip1_id = trip1.id
    trip2_id = trip2.id

    # Path A: Approve via owner_app
    resp1 = client.post(
        f"/api/v1/owner/approvals/settlement:{trip1_id}/resolve",
        json={"decision": "APPROVE"},
        headers=t["headers"],
    )
    assert resp1.status_code == 200
    assert send_slip_mock.await_count == 1
    assert "Driver ko Dena Hai (Net Payable): ₹1,200" in send_slip_mock.await_args.args[1]

    # Re-approving same settlement returns 409 and sends NO additional slip
    resp1_dup = client.post(
        f"/api/v1/owner/approvals/settlement:{trip1_id}/resolve",
        json={"decision": "APPROVE"},
        headers=t["headers"],
    )
    assert resp1_dup.status_code == 409
    assert send_slip_mock.await_count == 1

    # Path B: Approve via WhatsApp webhook
    body_b = json.dumps(
        _meta_button_webhook_payload(
            wamid=f"wamid.approve.{uuid.uuid4().hex}",
            from_phone="919876543105",
            payload_str=f"APPROVE:{q_approve_id}",
        )
    ).encode("utf-8")
    resp2 = client.post(
        "/api/v1/webhooks/whatsapp",
        content=body_b,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": _sign_body(body_b, "slip_secret_key"),
        },
    )
    assert resp2.status_code == 200
    assert send_slip_mock.await_count == 2
    assert "Driver se Lena Hai (Balance Bacha): ₹3,000" in send_slip_mock.await_args.args[1]

    # Tapping again with a new wamid (ALREADY_RESOLVED) sends NO extra slip
    body_b_dup = json.dumps(
        _meta_button_webhook_payload(
            wamid=f"wamid.dup.{uuid.uuid4().hex}",
            from_phone="919876543105",
            payload_str=f"APPROVE:{q_approve_id}",
        )
    ).encode("utf-8")
    resp2_dup = client.post(
        "/api/v1/webhooks/whatsapp",
        content=body_b_dup,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": _sign_body(body_b_dup, "slip_secret_key"),
        },
    )
    assert resp2_dup.status_code == 200
    assert send_slip_mock.await_count == 2

    # Path C: HOLD via WhatsApp sends NO settlement slip
    body_hold = json.dumps(
        _meta_button_webhook_payload(
            wamid=f"wamid.hold.{uuid.uuid4().hex}",
            from_phone="919876543105",
            payload_str=f"HOLD:{q_hold_id}",
        )
    ).encode("utf-8")
    resp_hold = client.post(
        "/api/v1/webhooks/whatsapp",
        content=body_hold,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": _sign_body(body_hold, "slip_secret_key"),
        },
    )
    assert resp_hold.status_code == 200
    assert send_slip_mock.await_count == 2

    # Verify Driver Khata PaymentTransaction recorded idempotently (exactly 1 per approved trip)
    txns1 = (
        await db_session.execute(
            select(PaymentTransaction).where(
                PaymentTransaction.company_id == cid,
                PaymentTransaction.trip_id == trip1_id,
                PaymentTransaction.transaction_type == PaymentTransactionType.DRIVER_SETTLEMENT,
            )
        )
    ).scalars().all()
    assert len(txns1) == 1
    assert float(txns1[0].net_amount) == 1200.0

    txns2 = (
        await db_session.execute(
            select(PaymentTransaction).where(
                PaymentTransaction.company_id == cid,
                PaymentTransaction.trip_id == trip2_id,
                PaymentTransaction.transaction_type == PaymentTransactionType.DRIVER_SETTLEMENT,
            )
        )
    ).scalars().all()
    assert len(txns2) == 1
    assert float(txns2[0].net_amount) == -3000.0


@pytest.mark.asyncio
async def test_cross_tenant_settlement_slip_preview_rls_isolation(client, db_session):
    """Test 6: Owner B cannot fetch GET /api/v1/owner/trips/{Owner_A_trip_id}/settlement-slip (returns 404)."""
    t_a = await _seed_tenant(db_session, suffix="isoA", phone_str="+919876543106")
    t_b = await _seed_tenant(db_session, suffix="isoB", phone_str="+919876543107")

    trip_a = await _create_completed_trip(
        db_session,
        company_id=t_a["company"].id,
        vehicle_id=t_a["vehicle"].id,
        driver_id=t_a["driver"].id,
        trip_code="Trip #701",
    )
    _add_advance(
        db_session,
        company_id=t_a["company"].id,
        trip_id=trip_a.id,
        driver_id=t_a["driver"].id,
        vehicle_id=t_a["vehicle"].id,
        amount=4000.0,
    )
    _add_expense(
        db_session,
        company_id=t_a["company"].id,
        trip_id=trip_a.id,
        driver_id=t_a["driver"].id,
        vehicle_id=t_a["vehicle"].id,
        category=ExpenseCategory.FUEL,
        amount=5500.0,
    )
    await db_session.commit()

    # Owner A succeeds
    ok_resp = client.get(
        f"/api/v1/owner/trips/{trip_a.id}/settlement-slip",
        headers=t_a["headers"],
    )
    assert ok_resp.status_code == 200
    data = ok_resp.json()
    assert data["breakdown"]["net_amount_inr"] == 1500
    assert data["breakdown"]["settlement_direction"] == "PAY_DRIVER"
    assert "Driver ko Dena Hai (Net Payable): ₹1,500" in data["whatsapp_text"]

    # Owner B gets 404
    denied_resp = client.get(
        f"/api/v1/owner/trips/{trip_a.id}/settlement-slip",
        headers=t_b["headers"],
    )
    assert denied_resp.status_code == 404
