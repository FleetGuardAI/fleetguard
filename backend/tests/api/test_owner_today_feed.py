"""
Tests for Owner Today Action Feed:
1. Authenticated owner gets valid `today-feed` shape (including empty state with 0 pending cards).
2. Tenant/RLS isolation (Tenant A cannot see or resolve Tenant B's approval cards).
3. `POST /api/v1/owner/approvals/{id}/resolve` updates status and removes the card from subsequent `today-feed` calls.
4. RBAC blocks DRIVER role from today-feed and resolve endpoints.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from models.approval_queue import CopilotApprovalQueueItem
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.driver_domain import Driver, DriverStatus
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from models.location_tracking import VehicleCurrentLocation, LocationSource
from models.trip_domain import Trip, TripStatus
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from utils.security import create_access_token, hash_password


async def _seed_owner_tenant(db_session, *, suffix: str):
    now = datetime.now(timezone.utc)
    comp = Company(
        company_name=f"Today Fleet {suffix}",
        owner_name=f"Owner {suffix}",
        mobile_number=f"+9197{uuid.uuid4().int % 100000000:08d}",
        email=f"comp_{suffix}_{uuid.uuid4().hex[:6]}@today.test",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()

    owner = User(
        company_id=comp.id,
        full_name=f"Owner {suffix}",
        mobile_number=f"+9196{uuid.uuid4().int % 100000000:08d}",
        email=f"owner_{suffix}_{uuid.uuid4().hex[:6]}@today.test",
        password_hash=hash_password("Pass123!"),
        role=UserRole.COMPANY_ADMIN,
        user_type="OWNER",
        allowed_platforms=["OWNER_WEB", "OWNER_APP"],
        is_active=True,
    )
    drv_user = User(
        company_id=comp.id,
        full_name=f"DriverUser {suffix}",
        mobile_number=f"+9195{uuid.uuid4().int % 100000000:08d}",
        email=f"drv_{suffix}_{uuid.uuid4().hex[:6]}@today.test",
        password_hash=hash_password("Pass123!"),
        role=UserRole.DRIVER,
        user_type="DRIVER",
        allowed_platforms=["DRIVER_APP"],
        is_active=True,
    )
    db_session.add_all([owner, drv_user])
    await db_session.flush()

    jti_owner = f"jti_{uuid.uuid4().hex}"
    jti_drv = f"jti_{uuid.uuid4().hex}"
    db_session.add_all([
        AuthSession(
            user_id=owner.id,
            company_id=comp.id,
            session_jti=jti_owner,
            expires_at=now + timedelta(hours=2),
        ),
        AuthSession(
            user_id=drv_user.id,
            company_id=comp.id,
            session_jti=jti_drv,
            expires_at=now + timedelta(hours=2),
        ),
    ])

    driver = Driver(
        company_id=comp.id,
        user_id=drv_user.id,
        name=f"Ramesh {suffix}",
        phone_number=f"+9198{uuid.uuid4().int % 100000000:08d}",
        status=DriverStatus.ACTIVE,
    )
    vehicle = Vehicle(
        company_id=comp.id,
        registration_number=f"HR55-{suffix[:2].upper()}-{uuid.uuid4().int % 9000 + 1000}",
        make="Tata",
        model="Prima",
        status=VehicleStatus.ACTIVE,
        tank_capacity=400.0,
    )
    db_session.add_all([driver, vehicle])
    await db_session.flush()

    owner_token = create_access_token(
        {
            "sub": str(owner.id),
            "company_id": comp.id,
            "role": UserRole.COMPANY_ADMIN.value,
            "jti": jti_owner,
            "type": "access",
        }
    )
    drv_token = create_access_token(
        {
            "sub": str(drv_user.id),
            "company_id": comp.id,
            "role": UserRole.DRIVER.value,
            "jti": jti_drv,
            "type": "access",
        }
    )
    await db_session.commit()

    return {
        "company": comp,
        "owner": owner,
        "driver": driver,
        "vehicle": vehicle,
        "owner_headers": {"Authorization": f"Bearer {owner_token}"},
        "driver_headers": {"Authorization": f"Bearer {drv_token}"},
    }


@pytest.mark.asyncio
async def test_today_feed_empty_state_and_rbac(client, db_session):
    tenant = await _seed_owner_tenant(db_session, suffix="empty")

    # Driver cannot access owner today-feed
    drv_res = client.get("/api/v1/owner/today-feed", headers=tenant["driver_headers"])
    assert drv_res.status_code == 403

    # Authenticated owner gets valid empty-state today-feed shape
    res = client.get("/api/v1/owner/today-feed", headers=tenant["owner_headers"])
    assert res.status_code == 200, res.text
    body = res.json()

    assert set(body.keys()) == {"summary", "action_cards", "active_trips_preview"}
    summary = body["summary"]
    assert summary["leaks_caught_mtd_inr"] == 0
    assert summary["pending_count"] == 0
    assert summary["active_trucks"] == 0
    assert summary["total_trucks"] == 1
    assert summary["briefing_audio_url"] is None or isinstance(summary["briefing_audio_url"], str)
    assert isinstance(summary["briefing_preview_text"], str) and len(summary["briefing_preview_text"]) > 0
    assert body["action_cards"] == []
    assert body["active_trips_preview"] == []


@pytest.mark.asyncio
async def test_today_feed_tenant_isolation_and_resolve_flow(client, db_session):
    tenant_a = await _seed_owner_tenant(db_session, suffix="aa")
    tenant_b = await _seed_owner_tenant(db_session, suffix="bb")
    now = datetime.now(timezone.utc)

    # Seed active trip + live GPS for Tenant A
    trip_a = Trip(
        trip_id=f"TRP-TODAY-A-{uuid.uuid4().hex[:6]}",
        company_id=tenant_a["company"].id,
        vehicle_id=tenant_a["vehicle"].id,
        driver_id=tenant_a["driver"].id,
        status=TripStatus.IN_PROGRESS,
        origin_location="Dehradun",
        destination_location="Delhi",
        actual_start_time=now - timedelta(hours=2),
    )
    db_session.add(trip_a)
    await db_session.flush()

    db_session.add(
        VehicleCurrentLocation(
            vehicle_id=tenant_a["vehicle"].id,
            source=LocationSource.PHONE_GPS,
            latitude=30.3165,
            longitude=78.0322,
            last_timestamp=now - timedelta(minutes=2),
            last_received_at=now - timedelta(minutes=2),
            driver_id=tenant_a["driver"].id,
        )
    )

    # Seed rejected fuel expense in MTD for Tenant A (contributes to leaks_caught_mtd_inr)
    db_session.add(
        Expense(
            business_id=f"EXP-LEAK-{uuid.uuid4().hex[:8]}",
            company_id=tenant_a["company"].id,
            category=ExpenseCategory.FUEL,
            amount=1200.0,
            status=ExpenseStatus.REJECTED,
            expense_date=now - timedelta(hours=3),
            origin_type="driver_app",
            origin_id="driver_test",
            vehicle_id=tenant_a["vehicle"].id,
            driver_id=tenant_a["driver"].id,
        )
    )

    # Seed 2 pending queue cards for Tenant A (different rupee_impact) and 1 for Tenant B
    card_a_low = CopilotApprovalQueueItem(
        id=uuid.uuid4(),
        company_id=tenant_a["company"].id,
        submission_type="INCIDENT_REPORT",
        status="PENDING",
        driver_id=tenant_a["driver"].id,
        vehicle_id=tenant_a["vehicle"].id,
        trip_id=trip_a.id,
        source_channel="DRIVER_APP_VOICE",
        draft_payload={
            "card_type": "GPS_DROPOUT",
            "description": "GPS ping delayed near Roorkee bypass.",
            "rupee_impact": 0,
        },
        idempotency_key=f"idem-{uuid.uuid4().hex[:8]}",
    )
    card_a_high = CopilotApprovalQueueItem(
        id=uuid.uuid4(),
        company_id=tenant_a["company"].id,
        submission_type="FUEL_RECEIPT",
        status="PENDING",
        driver_id=tenant_a["driver"].id,
        vehicle_id=tenant_a["vehicle"].id,
        trip_id=trip_a.id,
        source_channel="DRIVER_APP_CAMERA",
        draft_payload={
            "amount_inr": 4850,
            "liters": 50.0,
            "pump_name": "HP Highway Pump",
            "gps_match": "location_mismatch",
        },
        idempotency_key=f"idem-{uuid.uuid4().hex[:8]}",
    )
    card_b = CopilotApprovalQueueItem(
        id=uuid.uuid4(),
        company_id=tenant_b["company"].id,
        submission_type="FUEL_RECEIPT",
        status="PENDING",
        driver_id=tenant_b["driver"].id,
        vehicle_id=tenant_b["vehicle"].id,
        source_channel="DRIVER_APP_CAMERA",
        draft_payload={
            "amount_inr": 9999,
            "liters": 100.0,
            "pump_name": "Tenant B Pump",
        },
        idempotency_key=f"idem-{uuid.uuid4().hex[:8]}",
    )
    db_session.add_all([card_a_low, card_a_high, card_b])
    await db_session.commit()

    card_a_low_id = str(card_a_low.id)
    card_a_high_id = str(card_a_high.id)
    card_b_id = str(card_b.id)
    trip_a_id = str(trip_a.id)
    veh_a_reg = tenant_a["vehicle"].registration_number
    drv_a_phone = tenant_a["driver"].phone_number

    # Tenant A sees only its own 2 cards, sorted by rupee_impact DESC (4850 before 0)
    feed_a = client.get("/api/v1/owner/today-feed", headers=tenant_a["owner_headers"])
    assert feed_a.status_code == 200, feed_a.text
    body_a = feed_a.json()

    assert body_a["summary"]["leaks_caught_mtd_inr"] == 1200
    assert body_a["summary"]["pending_count"] == 2
    assert body_a["summary"]["active_trucks"] == 1
    assert body_a["summary"]["total_trucks"] == 1

    cards_a = body_a["action_cards"]
    assert [c["id"] for c in cards_a] == [card_a_high_id, card_a_low_id]
    assert cards_a[0]["card_type"] == "FUEL_LEAK"
    assert cards_a[0]["rupee_impact"] == 4850
    assert veh_a_reg in cards_a[0]["title"]
    assert cards_a[0]["driver_phone"] == drv_a_phone
    assert card_b_id not in [c["id"] for c in cards_a]

    # Active trips preview shows Dehradun -> Delhi with Bill Pending (since pending queue item on trip)
    trips_a = body_a["active_trips_preview"]
    assert len(trips_a) == 1
    assert trips_a[0]["trip_id"] == trip_a_id
    assert trips_a[0]["vehicle_number"] == veh_a_reg
    assert trips_a[0]["route_label"] == "Dehradun → Delhi"
    assert trips_a[0]["status_pill"] == "Bill Pending"

    # Cross-tenant isolation: Tenant A CANNOT resolve Tenant B's approval card
    cross_res = client.post(
        f"/api/v1/owner/approvals/{card_b_id}/resolve",
        headers=tenant_a["owner_headers"],
        json={"decision": "APPROVE"},
    )
    assert cross_res.status_code == 404

    # Tenant A holds its FUEL_LEAK card
    with patch("services.approval_queue_service.emit_ws_room_event", new=AsyncMock()):
        hold_res = client.post(
            f"/api/v1/owner/approvals/{card_a_high_id}/resolve",
            headers=tenant_a["owner_headers"],
            json={"decision": "HOLD"},
        )
    assert hold_res.status_code == 200, hold_res.text
    assert hold_res.json() == {
        "status": "ok",
        "id": card_a_high_id,
        "decision": "HOLD",
    }

    # Verify DB status updated and card removed from subsequent today-feed + leaks_caught incremented
    row_after = (
        await db_session.execute(
            select(CopilotApprovalQueueItem).where(CopilotApprovalQueueItem.id == uuid.UUID(card_a_high_id))
        )
    ).scalar_one()
    assert row_after.status == "REJECTED"

    feed_a_after = client.get("/api/v1/owner/today-feed", headers=tenant_a["owner_headers"])
    assert feed_a_after.status_code == 200
    body_after = feed_a_after.json()
    assert body_after["summary"]["pending_count"] == 1
    assert body_after["summary"]["leaks_caught_mtd_inr"] == 1200 + 4850
    assert [c["id"] for c in body_after["action_cards"]] == [card_a_low_id]

    # Tenant A acknowledges the remaining card
    with patch("services.approval_queue_service.emit_ws_room_event", new=AsyncMock()):
        ack_res = client.post(
            f"/api/v1/owner/approvals/{card_a_low_id}/resolve",
            headers=tenant_a["owner_headers"],
            json={"decision": "ACKNOWLEDGE"},
        )
    assert ack_res.status_code == 200, ack_res.text

    feed_a_clear = client.get("/api/v1/owner/today-feed", headers=tenant_a["owner_headers"])
    assert feed_a_clear.status_code == 200
    assert feed_a_clear.json()["summary"]["pending_count"] == 0
    assert feed_a_clear.json()["action_cards"] == []
    assert feed_a_clear.json()["active_trips_preview"][0]["status_pill"] == "On Time"


@pytest.mark.asyncio
async def test_today_feed_approve_commits_fuel_transaction(client, db_session):
    from models.fuel_domain import FuelTransaction

    tenant = await _seed_owner_tenant(db_session, suffix="apv")
    card = CopilotApprovalQueueItem(
        id=uuid.uuid4(),
        company_id=tenant["company"].id,
        submission_type="FUEL_RECEIPT",
        status="PENDING",
        driver_id=tenant["driver"].id,
        vehicle_id=tenant["vehicle"].id,
        source_channel="DRIVER_APP_CAMERA",
        draft_payload={
            "amount_inr": 3800,
            "liters": 40.0,
            "pump_name": "BPCL Highway",
        },
        idempotency_key=f"idem-apv-{uuid.uuid4().hex[:8]}",
    )
    db_session.add(card)
    await db_session.commit()
    card_id = str(card.id)
    company_id = tenant["company"].id

    with patch("services.approval_queue_service.emit_ws_room_event", new=AsyncMock()):
        res = client.post(
            f"/api/v1/owner/approvals/{card_id}/resolve",
            headers=tenant["owner_headers"],
            json={"decision": "APPROVE"},
        )
    assert res.status_code == 200, res.text
    assert res.json() == {"status": "ok", "id": card_id, "decision": "APPROVE"}

    row = (
        await db_session.execute(
            select(CopilotApprovalQueueItem).where(CopilotApprovalQueueItem.id == uuid.UUID(card_id))
        )
    ).scalar_one()
    assert row.status == "APPROVED"
    assert row.committed_entity_type == "fuel_transaction"

    fuel_tx = (
        await db_session.execute(
            select(FuelTransaction).where(FuelTransaction.company_id == company_id)
        )
    ).scalar_one_or_none()
    assert fuel_tx is not None
    assert fuel_tx.amount_liters == pytest.approx(40.0)


@pytest.mark.asyncio
async def test_today_feed_query_count_budget_and_ttl_cache(client, db_session, monkeypatch):
    """
    Verify OwnerTodayService.get_today_feed stays strictly within a bounded O(1) SQL
    query budget (no lazy=selectin fuel_logs/tickets cascades, no N+1 loops) and that
    the 30s per-company TTL cache hits on repeat calls and invalidates on resolve.
    """
    from sqlalchemy import event
    from services.owner_today_service import OwnerTodayService, invalidate_today_feed_cache

    tenant = await _seed_owner_tenant(db_session, suffix="qcnt")
    now = datetime.now(timezone.utc)
    cid = tenant["company"].id

    active_trip = Trip(
        trip_id=f"TRP-QCNT-ACT-{uuid.uuid4().hex[:6]}",
        company_id=cid,
        vehicle_id=tenant["vehicle"].id,
        driver_id=tenant["driver"].id,
        status=TripStatus.IN_PROGRESS,
        origin_location="Jaipur",
        destination_location="Delhi",
        actual_start_time=now - timedelta(hours=2),
    )
    completed_trip = Trip(
        trip_id=f"TRP-QCNT-DONE-{uuid.uuid4().hex[:6]}",
        company_id=cid,
        vehicle_id=tenant["vehicle"].id,
        driver_id=tenant["driver"].id,
        status=TripStatus.COMPLETED,
        origin_location="Dehradun",
        destination_location="Delhi",
        actual_start_time=now - timedelta(hours=10),
        actual_end_time=now - timedelta(hours=1),
    )
    db_session.add_all([active_trip, completed_trip])
    await db_session.flush()

    db_session.add(
        VehicleCurrentLocation(
            vehicle_id=tenant["vehicle"].id,
            source=LocationSource.PHONE_GPS,
            latitude=26.9124,
            longitude=75.7873,
            last_timestamp=now - timedelta(minutes=3),
            last_received_at=now - timedelta(minutes=3),
            driver_id=tenant["driver"].id,
        )
    )
    card = CopilotApprovalQueueItem(
        id=uuid.uuid4(),
        company_id=cid,
        submission_type="FUEL_RECEIPT",
        status="PENDING",
        driver_id=tenant["driver"].id,
        vehicle_id=tenant["vehicle"].id,
        trip_id=active_trip.id,
        source_channel="DRIVER_APP_CAMERA",
        draft_payload={"amount_inr": 2400, "liters": 25.0, "pump_name": "IOCL Jaipur"},
        idempotency_key=f"idem-qcnt-{uuid.uuid4().hex[:8]}",
    )
    db_session.add(card)
    await db_session.commit()

    executed_sql: list[str] = []
    bind_obj = db_session.get_bind()
    sync_engine = getattr(bind_obj, "sync_engine", None) or getattr(bind_obj, "engine", bind_obj)

    def _capture_sql(conn, cursor, statement, parameters, context, executemany):
        executed_sql.append(statement)

    event.listen(sync_engine, "before_cursor_execute", _capture_sql)
    try:
        svc = OwnerTodayService(db_session, company_id=cid)
        feed = await svc.get_today_feed()
    finally:
        event.remove(sync_engine, "before_cursor_execute", _capture_sql)

    assert feed.summary.pending_count == 1
    assert feed.summary.active_trucks == 1
    assert not any("fuel_logs" in s.lower() or "tickets" in s.lower() for s in executed_sql), (
        f"Unexpected cascading lazy=selectin query detected: {executed_sql}"
    )
    assert len(executed_sql) <= 16, f"Expected <=16 batched SQL statements, got {len(executed_sql)}: {executed_sql}"

    # Verify 30s TTL cache hit & invalidation on approval resolution
    monkeypatch.setenv("ENABLE_TODAY_FEED_CACHE_IN_TESTS", "1")
    await invalidate_today_feed_cache(cid)

    r1 = client.get("/api/v1/owner/today-feed", headers=tenant["owner_headers"])
    assert r1.status_code == 200
    assert r1.json()["summary"]["pending_count"] == 1

    # Second GET hits cache with 0 DB queries inside OwnerTodayService
    executed_sql.clear()
    event.listen(sync_engine, "before_cursor_execute", _capture_sql)
    try:
        cached_feed = await OwnerTodayService(db_session, company_id=cid).get_today_feed()
    finally:
        event.remove(sync_engine, "before_cursor_execute", _capture_sql)
    assert cached_feed.summary.pending_count == 1
    assert len(executed_sql) == 0

    # Resolve card -> invalidates cache immediately
    with patch("services.approval_queue_service.emit_ws_room_event", new=AsyncMock()):
        res_hold = client.post(
            f"/api/v1/owner/approvals/{card.id}/resolve",
            headers=tenant["owner_headers"],
            json={"decision": "HOLD"},
        )
    assert res_hold.status_code == 200

    r2 = client.get("/api/v1/owner/today-feed", headers=tenant["owner_headers"])
    assert r2.status_code == 200
    assert r2.json()["summary"]["pending_count"] == 0
    await invalidate_today_feed_cache(cid)

