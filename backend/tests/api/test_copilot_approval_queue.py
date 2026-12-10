"""
Tests for FleetGuard `copilot_approval_queue`, Driver App submissions,
Owner 1-tap approval/rejection, driver nudges, WebSocket event emission,
RBAC/CSRF/tenant isolation, and Alembic PostgreSQL RLS migration SQL.
"""

from __future__ import annotations

import io
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from alembic import command
from alembic.config import Config
from fastapi import Response
from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy import delete, func, select

import database
from config import settings
from infrastructure.llm.openai_provider import OpenAIProvider
from main import app
from models.approval_queue import CopilotApprovalQueueItem
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.document import Document
from models.driver_domain import Driver, DriverStatus
from models.evidence import Evidence
from models.expense_domain import Expense
from models.fuel_domain import FuelState, FuelTransaction
from models.operational_event import OperationalEvent
from models.proof_of_delivery import ProofOfDelivery
from models.trip_domain import Trip, TripStatus
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from schemas.copilot import ReceiptExtractionResult
from utils.auth_cookies import set_auth_cookies
from utils.security import create_access_token, hash_password


def _make_png_bytes(color=(20, 140, 75)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color=color).save(buf, format="PNG")
    return buf.getvalue()


async def _cleanup_tenants(company_ids: list[int]) -> None:
    if not company_ids:
        return
    async with database.async_session_factory() as session:
        await session.execute(
            delete(CopilotApprovalQueueItem).where(
                CopilotApprovalQueueItem.company_id.in_(company_ids)
            )
        )
        await session.execute(
            delete(ProofOfDelivery).where(ProofOfDelivery.company_id.in_(company_ids))
        )

        event_ids = (
            await session.execute(
                select(OperationalEvent.id).where(OperationalEvent.company_id.in_(company_ids))
            )
        ).scalars().all()
        if event_ids:
            await session.execute(delete(Evidence).where(Evidence.event_id.in_(event_ids)))

        vehicle_ids = (
            await session.execute(select(Vehicle.id).where(Vehicle.company_id.in_(company_ids)))
        ).scalars().all()
        if vehicle_ids:
            await session.execute(delete(FuelState).where(FuelState.vehicle_id.in_(vehicle_ids)))

        await session.execute(
            delete(FuelTransaction).where(FuelTransaction.company_id.in_(company_ids))
        )
        await session.execute(delete(Expense).where(Expense.company_id.in_(company_ids)))
        await session.execute(
            delete(OperationalEvent).where(OperationalEvent.company_id.in_(company_ids))
        )
        await session.execute(delete(Document).where(Document.company_id.in_(company_ids)))
        await session.execute(delete(Trip).where(Trip.company_id.in_(company_ids)))
        await session.execute(delete(Vehicle).where(Vehicle.company_id.in_(company_ids)))
        await session.execute(delete(Driver).where(Driver.company_id.in_(company_ids)))
        await session.execute(delete(AuthSession).where(AuthSession.company_id.in_(company_ids)))
        await session.execute(delete(User).where(User.company_id.in_(company_ids)))
        await session.execute(delete(Company).where(Company.id.in_(company_ids)))
        await session.commit()


async def _seed_two_tenants():
    uid = uuid.uuid4().hex[:8]
    digits = f"{uuid.uuid4().int % 9000 + 1000}"
    now = datetime.now(timezone.utc)
    jti_mgr_a = uuid.uuid4().hex
    jti_drv_a = uuid.uuid4().hex
    jti_mgr_b = uuid.uuid4().hex
    reg_a = f"UP-16-AQ-{digits}"
    reg_b = f"MH-12-AQ-{digits}"

    async with database.async_session_factory() as session:
        comp_a = Company(
            company_name=f"Approval Fleet A {uid}",
            owner_name="Owner A",
            mobile_number=f"+91950{uid[:7]}",
            email=f"aq_a_{uid}@test.local",
            status=CompanyStatus.ACTIVE,
        )
        comp_b = Company(
            company_name=f"Approval Fleet B {uid}",
            owner_name="Owner B",
            mobile_number=f"+91951{uid[:7]}",
            email=f"aq_b_{uid}@test.local",
            status=CompanyStatus.ACTIVE,
        )
        session.add_all([comp_a, comp_b])
        await session.flush()

        mgr_a = User(
            company_id=comp_a.id,
            full_name="Fleet Manager A",
            email=f"mgr_aq_a_{uid}@test.local",
            mobile_number=f"+91952{uid[:7]}",
            password_hash=hash_password("Pass#1234"),
            role=UserRole.FLEET_MANAGER,
            is_active=True,
        )
        drv_user_a = User(
            company_id=comp_a.id,
            full_name="Driver User A",
            email=f"drv_aq_a_{uid}@test.local",
            mobile_number=f"+91953{uid[:7]}",
            password_hash=hash_password("Pass#1234"),
            role=UserRole.DRIVER,
            user_type="DRIVER",
            is_active=True,
        )
        mgr_b = User(
            company_id=comp_b.id,
            full_name="Fleet Manager B",
            email=f"mgr_aq_b_{uid}@test.local",
            mobile_number=f"+91954{uid[:7]}",
            password_hash=hash_password("Pass#1234"),
            role=UserRole.FLEET_MANAGER,
            is_active=True,
        )
        session.add_all([mgr_a, drv_user_a, mgr_b])
        await session.flush()

        session.add_all([
            AuthSession(
                session_jti=jti_mgr_a,
                user_id=mgr_a.id,
                company_id=comp_a.id,
                expires_at=now + timedelta(hours=2),
            ),
            AuthSession(
                session_jti=jti_drv_a,
                user_id=drv_user_a.id,
                company_id=comp_a.id,
                expires_at=now + timedelta(hours=2),
            ),
            AuthSession(
                session_jti=jti_mgr_b,
                user_id=mgr_b.id,
                company_id=comp_b.id,
                expires_at=now + timedelta(hours=2),
            ),
        ])

        driver_a = Driver(
            company_id=comp_a.id,
            user_id=drv_user_a.id,
            name="Ramesh Driver",
            phone_number=f"+91961{uid[:7]}",
            status=DriverStatus.ACTIVE,
        )
        veh_a = Vehicle(
            company_id=comp_a.id,
            registration_number=reg_a,
            make="Tata",
            model="Prima",
            status=VehicleStatus.ACTIVE,
            tank_capacity=400.0,
        )
        veh_b = Vehicle(
            company_id=comp_b.id,
            registration_number=reg_b,
            make="Ashok",
            model="Captain",
            status=VehicleStatus.ACTIVE,
            tank_capacity=400.0,
        )
        session.add_all([driver_a, veh_a, veh_b])
        await session.flush()

        trip_a = Trip(
            trip_id=f"TRP-AQ-{uid}",
            company_id=comp_a.id,
            vehicle_id=veh_a.id,
            driver_id=driver_a.id,
            status=TripStatus.IN_PROGRESS,
            origin_location="Noida",
            destination_location="Jaipur",
            planned_distance=280.0,
        )
        session.add(trip_a)
        await session.commit()

    tok_mgr_a = create_access_token(
        {
            "sub": str(mgr_a.id),
            "company_id": comp_a.id,
            "role": UserRole.FLEET_MANAGER.value,
            "jti": jti_mgr_a,
            "type": "access",
        }
    )
    tok_drv_a = create_access_token(
        {
            "sub": str(drv_user_a.id),
            "company_id": comp_a.id,
            "role": UserRole.DRIVER.value,
            "jti": jti_drv_a,
            "type": "access",
        }
    )
    tok_mgr_b = create_access_token(
        {
            "sub": str(mgr_b.id),
            "company_id": comp_b.id,
            "role": UserRole.FLEET_MANAGER.value,
            "jti": jti_mgr_b,
            "type": "access",
        }
    )

    return {
        "comp_a_id": comp_a.id,
        "comp_b_id": comp_b.id,
        "mgr_a_id": mgr_a.id,
        "drv_a_id": driver_a.id,
        "drv_user_a_id": drv_user_a.id,
        "veh_a_id": veh_a.id,
        "veh_b_id": veh_b.id,
        "trip_a_id": trip_a.id,
        "reg_a": reg_a,
        "tok_mgr_a": tok_mgr_a,
        "tok_drv_a": tok_drv_a,
        "tok_mgr_b": tok_mgr_b,
    }


def _extract_cookies(access_token: str) -> dict[str, str]:
    resp = Response()
    csrf = set_auth_cookies(
        resp,
        access_token=access_token,
        remember_me=False,
    )
    return {
        settings.AUTH_COOKIE_NAME: access_token,
        settings.CSRF_COOKIE_NAME: csrf,
    }


@pytest.mark.asyncio
async def test_driver_submissions_stage_only_and_replay_idempotently():
    """
    1) Driver receipt/POD/incident submissions stage PENDING rows only,
       write 0 rows to fuel_transactions/operational_events, replay
       idempotently (200 OK) on duplicate Idempotency-Key, and emit
       post-commit approval_queue.created events to company owners.
    """
    data = await _seed_two_tenants()
    company_ids = [data["comp_a_id"], data["comp_b_id"]]
    png_bytes = _make_png_bytes()

    extraction = ReceiptExtractionResult(
        vehicle_reg_raw=data["reg_a"],
        amount_inr=4750.0,
        liters=50.0,
        rate_per_liter=95.0,
        occurred_at=datetime(2026, 12, 10, 9, 30, tzinfo=timezone.utc),
        pump_name="IndianOil Highway",
        odometer_km=125400,
        low_confidence_fields=[],
    )

    try:
        async with database.async_session_factory() as s:
            before_fuel = (
                await s.execute(
                    select(func.count(FuelTransaction.id)).where(
                        FuelTransaction.company_id == data["comp_a_id"]
                    )
                )
            ).scalar_one()
            before_ev = (
                await s.execute(
                    select(func.count(OperationalEvent.id)).where(
                        OperationalEvent.company_id == data["comp_a_id"]
                    )
                )
            ).scalar_one()

        with (
            patch.object(
                OpenAIProvider,
                "extract_structured_from_image",
                new=AsyncMock(return_value=extraction),
            ) as mock_ocr,
            patch(
                "routers.driver_submissions.emit_ws_room_event",
                new=AsyncMock(),
            ) as mock_emit,
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                idem_receipt = f"drv-rcpt-{uuid.uuid4().hex[:10]}"
                res1 = await client.post(
                    "/api/v1/driver/submissions/receipt",
                    headers={
                        "Authorization": f"Bearer {data['tok_drv_a']}",
                        "Idempotency-Key": idem_receipt,
                    },
                    files={"file": ("diesel.png", png_bytes, "image/png")},
                    data={"gps_lat": "28.5355", "gps_lng": "77.3910"},
                )
                assert res1.status_code == 201, res1.text
                item1 = res1.json()
                assert item1["status"] == "PENDING"
                assert item1["submission_type"] == "FUEL_RECEIPT"
                assert item1["vehicle_id"] == data["veh_a_id"]
                assert item1["trip_id"] == data["trip_a_id"]
                assert item1["draft_payload"]["amount_inr"] == 4750.0
                assert mock_ocr.await_count == 1
                mock_emit.assert_awaited_once()
                room_arg, evt_arg, payload_arg = mock_emit.await_args.args
                assert room_arg == f"company:{data['comp_a_id']}:owners"
                assert evt_arg == "approval_queue.created"
                assert payload_arg["id"] == item1["id"]

                # Duplicate Idempotency-Key replays 200 without re-running OCR
                res_replay = await client.post(
                    "/api/v1/driver/submissions/receipt",
                    headers={
                        "Authorization": f"Bearer {data['tok_drv_a']}",
                        "Idempotency-Key": idem_receipt,
                    },
                    files={"file": ("diesel.png", png_bytes, "image/png")},
                )
                assert res_replay.status_code == 200, res_replay.text
                assert res_replay.json()["id"] == item1["id"]
                assert mock_ocr.await_count == 1

                # POD + incident submissions
                res_pod = await client.post(
                    "/api/v1/driver/submissions/pod",
                    headers={
                        "Authorization": f"Bearer {data['tok_drv_a']}",
                        "Idempotency-Key": f"drv-pod-{uuid.uuid4().hex[:10]}",
                    },
                    files={"file": ("pod.png", png_bytes, "image/png")},
                    data={"receiver_name": "Warehouse Gate 2", "remarks": "Signed cleanly"},
                )
                assert res_pod.status_code == 201, res_pod.text
                assert res_pod.json()["submission_type"] == "POD_UPLOAD"
                assert res_pod.json()["status"] == "PENDING"

                res_inc = await client.post(
                    "/api/v1/driver/submissions/incident",
                    headers={
                        "Authorization": f"Bearer {data['tok_drv_a']}",
                        "Idempotency-Key": f"drv-inc-{uuid.uuid4().hex[:10]}",
                    },
                    json={"title": "Tyre Puncture", "description": "Rear left outer tyre flat near NH48"},
                )
                assert res_inc.status_code == 201, res_inc.text
                assert res_inc.json()["submission_type"] == "INCIDENT_REPORT"
                assert res_inc.json()["draft_payload"]["priority"] == "high"

                # Driver can list their own submissions
                res_mine = await client.get(
                    "/api/v1/driver/submissions/mine",
                    headers={"Authorization": f"Bearer {data['tok_drv_a']}"},
                )
                assert res_mine.status_code == 200
                assert res_mine.json()["total_count"] == 3

        # Confirm ZERO domain writes occurred on driver submission
        async with database.async_session_factory() as s:
            after_fuel = (
                await s.execute(
                    select(func.count(FuelTransaction.id)).where(
                        FuelTransaction.company_id == data["comp_a_id"]
                    )
                )
            ).scalar_one()
            after_ev = (
                await s.execute(
                    select(func.count(OperationalEvent.id)).where(
                        OperationalEvent.company_id == data["comp_a_id"]
                    )
                )
            ).scalar_one()
            assert after_fuel == before_fuel
            assert after_ev == before_ev
    finally:
        await _cleanup_tenants(company_ids)


@pytest.mark.asyncio
async def test_owner_approve_commits_fuel_and_event_with_overrides_and_double_approve_conflicts():
    """
    2) Owner /approve commits FuelTransaction + OperationalEvent with committed_event_id,
       applies inline overrides, emits approval_queue.resolved WS pushes to owners & driver,
       and returns 409 Conflict on a second /approve.
    """
    data = await _seed_two_tenants()
    company_ids = [data["comp_a_id"], data["comp_b_id"]]
    png_bytes = _make_png_bytes()

    extraction = ReceiptExtractionResult(
        vehicle_reg_raw=data["reg_a"],
        amount_inr=4500.0,
        liters=48.0,
        rate_per_liter=93.75,
        occurred_at=datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc),
        pump_name="BPCL Express",
        odometer_km=125500,
        low_confidence_fields=["amount_inr"],
    )

    try:
        with (
            patch.object(
                OpenAIProvider,
                "extract_structured_from_image",
                new=AsyncMock(return_value=extraction),
            ),
            patch("routers.driver_submissions.emit_ws_room_event", new=AsyncMock()),
            patch("services.approval_queue_service.emit_ws_room_event", new=AsyncMock()) as mock_resolve_ws,
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                sub_res = await client.post(
                    "/api/v1/driver/submissions/receipt",
                    headers={
                        "Authorization": f"Bearer {data['tok_drv_a']}",
                        "Idempotency-Key": f"approve-test-{uuid.uuid4().hex[:8]}",
                    },
                    files={"file": ("fuel.png", png_bytes, "image/png")},
                )
                assert sub_res.status_code == 201
                item_id = sub_res.json()["id"]

                # Owner lists pending items via Bearer token
                list_res = await client.get(
                    "/api/v1/copilot/approvals?status=PENDING",
                    headers={"Authorization": f"Bearer {data['tok_mgr_a']}"},
                )
                assert list_res.status_code == 200
                assert any(i["id"] == item_id for i in list_res.json()["items"])

                # Owner 1-tap approves with inline override on amount_inr
                approve_res = await client.post(
                    f"/api/v1/copilot/approvals/{item_id}/approve",
                    headers={"Authorization": f"Bearer {data['tok_mgr_a']}"},
                    json={"overrides": {"amount_inr": 4820.0}},
                )
                assert approve_res.status_code == 200, approve_res.text
                approved = approve_res.json()
                assert approved["status"] == "APPROVED"
                assert approved["committed_entity_type"] == "fuel_transaction"
                assert approved["committed_entity_id"] is not None
                assert approved["committed_event_id"] is not None

                # Both owners and driver receive post-commit WS resolution event
                rooms_called = [(c.args[0], c.args[1]) for c in mock_resolve_ws.await_args_list]
                assert (f"company:{data['comp_a_id']}:owners", "approval_queue.resolved") in rooms_called
                assert (
                    f"company:{data['comp_a_id']}:driver:{data['drv_a_id']}",
                    "approval_queue.resolved",
                ) in rooms_called

                # Second approve must return 409 Conflict
                second_res = await client.post(
                    f"/api/v1/copilot/approvals/{item_id}/approve",
                    headers={"Authorization": f"Bearer {data['tok_mgr_a']}"},
                )
                assert second_res.status_code == 409

        async with database.async_session_factory() as s:
            tx = (
                await s.execute(
                    select(FuelTransaction).where(
                        FuelTransaction.id == int(approved["committed_entity_id"]),
                        FuelTransaction.company_id == data["comp_a_id"],
                    )
                )
            ).scalar_one()
            assert tx.total_cost == pytest.approx(4820.0)
            assert str(tx.operational_event_id) == approved["committed_event_id"]

            ev = (
                await s.execute(
                    select(OperationalEvent).where(
                        OperationalEvent.id == uuid.UUID(approved["committed_event_id"]),
                        OperationalEvent.company_id == data["comp_a_id"],
                    )
                )
            ).scalar_one()
            assert ev.company_id == data["comp_a_id"]
    finally:
        await _cleanup_tenants(company_ids)


@pytest.mark.asyncio
async def test_owner_reject_sets_rejected_without_fuel_writes():
    """
    3) Owner /reject transitions PENDING -> REJECTED, saves rejection_reason,
       emits approval_queue.resolved, and writes 0 rows to fuel_transactions.
    """
    data = await _seed_two_tenants()
    company_ids = [data["comp_a_id"], data["comp_b_id"]]
    png_bytes = _make_png_bytes()

    extraction = ReceiptExtractionResult(
        vehicle_reg_raw=data["reg_a"],
        amount_inr=3000.0,
        liters=32.0,
        rate_per_liter=93.75,
    )

    try:
        with (
            patch.object(
                OpenAIProvider,
                "extract_structured_from_image",
                new=AsyncMock(return_value=extraction),
            ),
            patch("routers.driver_submissions.emit_ws_room_event", new=AsyncMock()),
            patch("services.approval_queue_service.emit_ws_room_event", new=AsyncMock()) as mock_resolve_ws,
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                sub_res = await client.post(
                    "/api/v1/driver/submissions/receipt",
                    headers={
                        "Authorization": f"Bearer {data['tok_drv_a']}",
                        "Idempotency-Key": f"reject-test-{uuid.uuid4().hex[:8]}",
                    },
                    files={"file": ("fuel.png", png_bytes, "image/png")},
                )
                assert sub_res.status_code == 201
                item_id = sub_res.json()["id"]

                rej_res = await client.post(
                    f"/api/v1/copilot/approvals/{item_id}/reject",
                    headers={"Authorization": f"Bearer {data['tok_mgr_a']}"},
                    json={"rejection_reason": "Blurry receipt image, please re-upload"},
                )
                assert rej_res.status_code == 200, rej_res.text
                rejected = rej_res.json()
                assert rejected["status"] == "REJECTED"
                assert rejected["rejection_reason"] == "Blurry receipt image, please re-upload"
                assert rejected["committed_event_id"] is None

                rooms_called = [(c.args[0], c.args[1]) for c in mock_resolve_ws.await_args_list]
                assert (
                    f"company:{data['comp_a_id']}:driver:{data['drv_a_id']}",
                    "approval_queue.resolved",
                ) in rooms_called

        async with database.async_session_factory() as s:
            fuel_count = (
                await s.execute(
                    select(func.count(FuelTransaction.id)).where(
                        FuelTransaction.company_id == data["comp_a_id"]
                    )
                )
            ).scalar_one()
            assert fuel_count == 0
    finally:
        await _cleanup_tenants(company_ids)


@pytest.mark.asyncio
async def test_rbac_csrf_cookie_bearer_and_cross_tenant_isolation():
    """
    4) Enforces strict RBAC, CSRF double-submit on cookie-auth web requests,
       Bearer auth support for Owner App, and 404 cross-tenant isolation.
    """
    data = await _seed_two_tenants()
    company_ids = [data["comp_a_id"], data["comp_b_id"]]
    png_bytes = _make_png_bytes()

    extraction = ReceiptExtractionResult(
        vehicle_reg_raw=data["reg_a"],
        amount_inr=1200.0,
        liters=12.5,
        rate_per_liter=96.0,
    )

    try:
        with (
            patch.object(
                OpenAIProvider,
                "extract_structured_from_image",
                new=AsyncMock(return_value=extraction),
            ),
            patch("routers.driver_submissions.emit_ws_room_event", new=AsyncMock()),
            patch("services.approval_queue_service.emit_ws_room_event", new=AsyncMock()),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                # Manager cannot submit to driver-only endpoint (403)
                mgr_submit = await client.post(
                    "/api/v1/driver/submissions/incident",
                    headers={
                        "Authorization": f"Bearer {data['tok_mgr_a']}",
                        "Idempotency-Key": "mgr-blocked-1",
                    },
                    json={"title": "Test", "description": "Manager trying driver endpoint"},
                )
                assert mgr_submit.status_code == 403

                # Driver cannot access owner approval queue (403)
                drv_list = await client.get(
                    "/api/v1/copilot/approvals",
                    headers={"Authorization": f"Bearer {data['tok_drv_a']}"},
                )
                assert drv_list.status_code == 403

                # Driver creates valid PENDING item
                sub_res = await client.post(
                    "/api/v1/driver/submissions/receipt",
                    headers={
                        "Authorization": f"Bearer {data['tok_drv_a']}",
                        "Idempotency-Key": f"rbac-test-{uuid.uuid4().hex[:8]}",
                    },
                    files={"file": ("fuel.png", png_bytes, "image/png")},
                )
                assert sub_res.status_code == 201
                item_id = sub_res.json()["id"]

                # Tenant B manager gets 404 on Tenant A's item
                cross_approve = await client.post(
                    f"/api/v1/copilot/approvals/{item_id}/approve",
                    headers={"Authorization": f"Bearer {data['tok_mgr_b']}"},
                )
                assert cross_approve.status_code == 404

                # Tenant B manager gets 404 when nudging Tenant A's driver
                cross_nudge = await client.post(
                    f"/api/v1/copilot/drivers/{data['drv_a_id']}/nudge",
                    headers={"Authorization": f"Bearer {data['tok_mgr_b']}"},
                    json={"topic": "upload_receipt"},
                )
                assert cross_nudge.status_code == 404

                # Web cookie auth WITHOUT X-CSRF-Token returns 403
                mgr_cookies = _extract_cookies(data["tok_mgr_a"])
                client.cookies.update(mgr_cookies)
                no_csrf = await client.post(
                    f"/api/v1/copilot/approvals/{item_id}/approve",
                )
                assert no_csrf.status_code == 403

                # Web cookie auth WITH matching X-CSRF-Token succeeds
                with_csrf = await client.post(
                    f"/api/v1/copilot/approvals/{item_id}/approve",
                    headers={"X-CSRF-Token": mgr_cookies[settings.CSRF_COOKIE_NAME]},
                )
                assert with_csrf.status_code == 200
                assert with_csrf.json()["status"] == "APPROVED"
    finally:
        await _cleanup_tenants(company_ids)


@pytest.mark.asyncio
async def test_driver_nudge_emits_ws_event_and_enforces_rbac():
    """
    5) Owner nudge endpoint emits `driver.nudge` to `company:{cid}:driver:{did}`,
       validates trip ownership, and blocks DRIVER callers with 403.
    """
    data = await _seed_two_tenants()
    company_ids = [data["comp_a_id"], data["comp_b_id"]]

    try:
        with patch("routers.copilot.emit_ws_room_event", new=AsyncMock()) as mock_nudge_ws:
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                drv_res = await client.post(
                    f"/api/v1/copilot/drivers/{data['drv_a_id']}/nudge",
                    headers={"Authorization": f"Bearer {data['tok_mgr_a']}"},
                    json={
                        "topic": "upload_receipt",
                        "trip_id": data["trip_a_id"],
                        "note": "Please upload Jaipur highway diesel bill",
                    },
                )
                assert drv_res.status_code == 200, drv_res.text
                body = drv_res.json()
                assert body["success"] is True
                assert body["driver_id"] == data["drv_a_id"]
                assert body["topic"] == "upload_receipt"

                mock_nudge_ws.assert_awaited_once()
                room_arg, evt_arg, payload_arg = mock_nudge_ws.await_args.args
                assert room_arg == f"company:{data['comp_a_id']}:driver:{data['drv_a_id']}"
                assert evt_arg == "driver.nudge"
                assert payload_arg["trip_id"] == data["trip_a_id"]

                # Driver cannot invoke owner nudge endpoint
                forbidden_res = await client.post(
                    f"/api/v1/copilot/drivers/{data['drv_a_id']}/nudge",
                    headers={"Authorization": f"Bearer {data['tok_drv_a']}"},
                    json={"topic": "upload_receipt"},
                )
                assert forbidden_res.status_code == 403
    finally:
        await _cleanup_tenants(company_ids)


def test_alembic_copilot_approval_queue_offline_rls_sql(monkeypatch, capsys):
    """
    6) Verify Alembic offline PostgreSQL SQL upgrade/downgrade emits strict RLS
       (ENABLE + FORCE + tenant_isolation_copilot_approval_queue policy).
    """
    backend_dir = Path(__file__).resolve().parents[2]
    alembic_ini = backend_dir / "alembic.ini"
    monkeypatch.setenv("OVERRIDE_DATABASE_URL", "postgresql://user:pass@localhost:5432/fleetguard")

    cfg_up = Config(str(alembic_ini))
    cfg_up.config_file_name = None
    cfg_up.set_main_option("script_location", str(backend_dir / "migrations"))
    command.upgrade(cfg_up, "b1c2d3e4f5a6:c2d3e4f5a6b7", sql=True)
    up_sql = capsys.readouterr().out

    assert "CREATE TABLE copilot_approval_queue" in up_sql
    assert "ALTER TABLE copilot_approval_queue ENABLE ROW LEVEL SECURITY;" in up_sql
    assert "ALTER TABLE copilot_approval_queue FORCE ROW LEVEL SECURITY;" in up_sql
    assert (
        "CREATE POLICY tenant_isolation_copilot_approval_queue ON copilot_approval_queue"
        in up_sql
    )
    assert "current_setting('app.current_company_id', true)" in up_sql
    assert "WITH CHECK" in up_sql

    cfg_down = Config(str(alembic_ini))
    cfg_down.config_file_name = None
    cfg_down.set_main_option("script_location", str(backend_dir / "migrations"))
    command.downgrade(cfg_down, "c2d3e4f5a6b7:b1c2d3e4f5a6", sql=True)
    down_sql = capsys.readouterr().out

    assert (
        "DROP POLICY IF EXISTS tenant_isolation_copilot_approval_queue ON copilot_approval_queue;"
        in down_sql
    )
    assert "ALTER TABLE copilot_approval_queue NO FORCE ROW LEVEL SECURITY;" in down_sql
    assert "ALTER TABLE copilot_approval_queue DISABLE ROW LEVEL SECURITY;" in down_sql
    assert "DROP TABLE copilot_approval_queue;" in down_sql
