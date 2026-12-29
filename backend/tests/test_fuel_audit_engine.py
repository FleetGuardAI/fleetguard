"""
Tests for the 3-Check Fuel Receipt Audit Engine & Gated WhatsApp Alerts:
1. Clean receipt: valid mileage, unique bill, on-route pump -> is_flagged=False,
   rupee_impact_inr=0, WhatsApp alert NOT triggered.
2. Check 1 (Duplicate): same attachment SHA-256 OR same bill_number + amount ->
   DUPLICATE_BILL flagged, rupee_impact_inr == claimed_amount, WhatsApp triggered.
3. Check 2 (Abnormal Mileage): claimed 52L for 136 km at 4 km/L -> ABNORMAL_MILEAGE
   flagged with accurate rupee excess, WhatsApp triggered; variance < Rs 500 does NOT flag.
4. Check 3 (Location Mismatch): pump 40 km away from nearest GPS / FASTag crossing ->
   LOCATION_MISMATCH flagged, WhatsApp triggered.
5. Graceful Degradation: missing GPS & FASTag data does not raise an error; Check 1 still runs.
6. End-to-End Feed Check: flagged receipt appears in GET /api/v1/owner/today-feed with
   FUEL_LEAK card, audited explanation, and rupee_impact; holding increments leaks_caught_mtd_inr.
7. BackgroundTasks session safety: dispatch_approval_alert_background opens its own fresh DB session.
"""

from __future__ import annotations

import io
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from PIL import Image
from sqlalchemy import select

import database
from config import settings
from infrastructure.llm.openai_provider import OpenAIProvider
from models.approval_queue import CopilotApprovalQueueItem
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.driver_domain import Driver, DriverStatus
from models.location_tracking import LocationSource, VehicleLocation
from models.trip_domain import Trip, TripStatus
from models.ulip import FastagTollTransaction
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from schemas.copilot import ReceiptExtractionResult
from services.fuel_audit_service import audit_fuel_receipt
from services.receipt_extraction_service import OdometerOcrExtractionSchema
from services.whatsapp_service import WhatsAppService, dispatch_approval_alert_background
from utils.security import create_access_token, hash_password


def _make_png_bytes(color=(25, 130, 80), size=(12, 12)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=color).save(buf, format="PNG")
    return buf.getvalue()


async def _seed_fleet(db_session, *, suffix: str):
    now = datetime.now(timezone.utc)
    comp = Company(
        company_name=f"Audit Fleet {suffix}",
        owner_name=f"Owner {suffix}",
        mobile_number=f"+9198{uuid.uuid4().int % 100000000:08d}",
        email=f"audit_{suffix}_{uuid.uuid4().hex[:6]}@audit.test",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()

    owner = User(
        company_id=comp.id,
        full_name=f"Owner {suffix}",
        mobile_number=comp.mobile_number,
        email=f"audit_own_{suffix}_{uuid.uuid4().hex[:6]}@audit.test",
        password_hash=hash_password("Pass123!"),
        role=UserRole.COMPANY_ADMIN,
        user_type="OWNER",
        allowed_platforms=["OWNER_WEB", "OWNER_APP"],
        is_active=True,
    )
    drv_user = User(
        company_id=comp.id,
        full_name=f"Driver {suffix}",
        mobile_number=f"+9193{uuid.uuid4().int % 100000000:08d}",
        email=f"audit_drv_{suffix}_{uuid.uuid4().hex[:6]}@audit.test",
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
        phone_number=f"+9194{uuid.uuid4().int % 100000000:08d}",
        status=DriverStatus.ACTIVE,
    )
    vehicle = Vehicle(
        company_id=comp.id,
        registration_number=f"HR55-AU-{uuid.uuid4().int % 9000 + 1000}",
        make="Tata",
        model="Prima",
        status=VehicleStatus.ACTIVE,
        tank_capacity=400.0,
    )
    db_session.add_all([driver, vehicle])
    await db_session.flush()

    trip = Trip(
        trip_id=f"TRP-AU-{uuid.uuid4().hex[:6]}",
        company_id=comp.id,
        vehicle_id=vehicle.id,
        driver_id=driver.id,
        status=TripStatus.IN_PROGRESS,
        origin_location="Dehradun",
        destination_location="Delhi",
        planned_distance=136.0,
        actual_start_time=now - timedelta(hours=4),
    )
    db_session.add(trip)
    await db_session.flush()

    owner_tok = create_access_token(
        {
            "sub": str(owner.id),
            "company_id": comp.id,
            "role": UserRole.COMPANY_ADMIN.value,
            "jti": jti_owner,
            "type": "access",
        }
    )
    drv_tok = create_access_token(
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
        "company_id": comp.id,
        "owner_id": owner.id,
        "driver_id": driver.id,
        "vehicle_id": vehicle.id,
        "vehicle_reg": vehicle.registration_number,
        "trip_id": trip.id,
        "owner_headers": {"Authorization": f"Bearer {owner_tok}"},
        "driver_headers": {"Authorization": f"Bearer {drv_tok}"},
    }


@pytest.mark.asyncio
async def test_clean_receipt_does_not_flag_or_trigger_whatsapp(client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_ENABLED", True)
    data = await _seed_fleet(db_session, suffix="clean")
    now = datetime.now(timezone.utc)

    # Seed GPS points ~136 km apart along Dehradun -> Delhi & pump on-route
    db_session.add_all([
        VehicleLocation(
            vehicle_id=data["vehicle_id"],
            company_id=data["company_id"],
            latitude=30.3165,
            longitude=78.0322,
            timestamp=now - timedelta(hours=3),
            source=LocationSource.HARDWARE_GPS,
        ),
        VehicleLocation(
            vehicle_id=data["vehicle_id"],
            company_id=data["company_id"],
            latitude=29.2000,
            longitude=77.4500,
            timestamp=now - timedelta(minutes=15),
            source=LocationSource.HARDWARE_GPS,
        ),
    ])
    await db_session.commit()

    # 136 km / 4 kmpl = 34L expected. Claim 35L (~Rs 3,325) -> within 25% tolerance; pump on route.
    extraction = ReceiptExtractionResult(
        vehicle_reg_raw=data["vehicle_reg"],
        amount_inr=3325.0,
        liters=35.0,
        rate_per_liter=95.0,
        occurred_at=now - timedelta(minutes=10),
        pump_name="Highway IOCL",
        bill_number="INV-CLEAN-001",
        pump_lat=29.2100,
        pump_lng=77.4600,
    )

    wa_bg_mock = AsyncMock()
    with (
        patch.object(OpenAIProvider, "extract_structured_from_image", new=AsyncMock(return_value=extraction)),
        patch("routers.driver_submissions.emit_ws_room_event", new=AsyncMock()),
        patch("routers.driver_submissions.dispatch_approval_alert_background", new=wa_bg_mock),
    ):
        res = client.post(
            "/api/v1/driver/submissions/receipt",
            headers={**data["driver_headers"], "Idempotency-Key": f"clean-{uuid.uuid4().hex[:8]}"},
            files={"file": ("clean.png", _make_png_bytes(), "image/png")},
        )

    assert res.status_code == 201, res.text
    body = res.json()
    assert body["audit_flags"] == []
    assert body["rupee_impact_inr"] == 0
    assert wa_bg_mock.call_count == 0


@pytest.mark.asyncio
async def test_duplicate_bill_sha256_and_bill_number_trigger_whatsapp(client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_ENABLED", True)
    data = await _seed_fleet(db_session, suffix="dup")
    now = datetime.now(timezone.utc)
    png_bytes = _make_png_bytes(color=(10, 20, 30))

    # First clean submission (no distance check interference; amount small/normal)
    first_ext = ReceiptExtractionResult(
        vehicle_reg_raw=data["vehicle_reg"],
        amount_inr=2000.0,
        liters=20.0,
        rate_per_liter=100.0,
        occurred_at=now - timedelta(minutes=20),
        pump_name="BPCL Pump",
        bill_number="BILL-9988",
    )
    wa_bg_mock = AsyncMock()
    with (
        patch.object(OpenAIProvider, "extract_structured_from_image", new=AsyncMock(return_value=first_ext)),
        patch("routers.driver_submissions.emit_ws_room_event", new=AsyncMock()),
        patch("routers.driver_submissions.dispatch_approval_alert_background", new=wa_bg_mock),
    ):
        r1 = client.post(
            "/api/v1/driver/submissions/receipt",
            headers={**data["driver_headers"], "Idempotency-Key": f"dup-1-{uuid.uuid4().hex[:8]}"},
            files={"file": ("bill1.png", png_bytes, "image/png")},
        )
    assert r1.status_code == 201
    assert wa_bg_mock.call_count == 0

    # Second submission with same image bytes (SHA-256 duplicate) -> DUPLICATE_BILL + WhatsApp triggered
    with (
        patch.object(OpenAIProvider, "extract_structured_from_image", new=AsyncMock(return_value=first_ext)),
        patch("routers.driver_submissions.emit_ws_room_event", new=AsyncMock()),
        patch("routers.driver_submissions.dispatch_approval_alert_background", new=wa_bg_mock),
    ):
        r2 = client.post(
            "/api/v1/driver/submissions/receipt",
            headers={**data["driver_headers"], "Idempotency-Key": f"dup-2-{uuid.uuid4().hex[:8]}"},
            files={"file": ("bill1_copy.png", png_bytes, "image/png")},
        )
    assert r2.status_code == 201, r2.text
    b2 = r2.json()
    assert "DUPLICATE_BILL" in b2["audit_flags"]
    assert b2["rupee_impact_inr"] == 2000
    assert wa_bg_mock.call_count == 1

    # Third submission with DIFFERENT image bytes but same bill_number + amount -> DUPLICATE_BILL
    wa_bg_mock.reset_mock()
    diff_png = _make_png_bytes(color=(200, 100, 50), size=(14, 14))
    with (
        patch.object(OpenAIProvider, "extract_structured_from_image", new=AsyncMock(return_value=first_ext)),
        patch("routers.driver_submissions.emit_ws_room_event", new=AsyncMock()),
        patch("routers.driver_submissions.dispatch_approval_alert_background", new=wa_bg_mock),
    ):
        r3 = client.post(
            "/api/v1/driver/submissions/receipt",
            headers={**data["driver_headers"], "Idempotency-Key": f"dup-3-{uuid.uuid4().hex[:8]}"},
            files={"file": ("bill3.png", diff_png, "image/png")},
        )
    assert r3.status_code == 201, r3.text
    b3 = r3.json()
    assert "DUPLICATE_BILL" in b3["audit_flags"]
    assert b3["rupee_impact_inr"] == 2000
    assert wa_bg_mock.call_count == 1


@pytest.mark.asyncio
async def test_abnormal_mileage_threshold_and_today_feed_end_to_end(client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_ENABLED", True)
    data = await _seed_fleet(db_session, suffix="mil")
    now = datetime.now(timezone.utc)

    # Seed a single recent GPS ping so the truck is not flagged as GPS-offline in Zero-FASTag mode,
    # while still keeping < 2 GPS pings so Check 2 falls back to planned_distance (136 km).
    db_session.add(
        VehicleLocation(
            vehicle_id=data["vehicle_id"],
            company_id=data["company_id"],
            latitude=29.5000,
            longitude=77.5000,
            timestamp=now - timedelta(minutes=10),
            source=LocationSource.PHONE_GPS,
        )
    )
    await db_session.commit()

    # 1. Variance under Rs 500 does NOT flag
    # 136 km planned trip / 4 kmpl = 34L expected. Claim 43L (> 25% of 34 = 42.5L),
    # at Rs 50/L excess = 9L * 50 = Rs 450 (< Rs 500 min impact) -> NOT flagged
    low_var_res = await audit_fuel_receipt(
        db_session,
        data["company_id"],
        {"amount_inr": 2150.0, "liters": 43.0, "occurred_at": now},
        data["vehicle_id"],
        data["trip_id"],
    )
    assert low_var_res.is_flagged is False
    assert low_var_res.rupee_impact_inr == 0

    # 2. Claimed 52L (Rs 4,850) for 136 km at 4 km/L -> expected 34L, excess 18L -> ~Rs 1,679
    high_ext = ReceiptExtractionResult(
        vehicle_reg_raw=data["vehicle_reg"],
        amount_inr=4850.0,
        liters=52.0,
        rate_per_liter=93.27,
        occurred_at=now - timedelta(minutes=5),
        pump_name="NH58 Diesel Point",
        bill_number="NH58-771",
    )
    wa_bg_mock = AsyncMock()
    with (
        patch.object(OpenAIProvider, "extract_structured_from_image", new=AsyncMock(return_value=high_ext)),
        patch("routers.driver_submissions.emit_ws_room_event", new=AsyncMock()),
        patch("routers.driver_submissions.dispatch_approval_alert_background", new=wa_bg_mock),
    ):
        sub_res = client.post(
            "/api/v1/driver/submissions/receipt",
            headers={**data["driver_headers"], "Idempotency-Key": f"mil-{uuid.uuid4().hex[:8]}"},
            files={"file": ("mil.png", _make_png_bytes(color=(77, 88, 99)), "image/png")},
        )
    assert sub_res.status_code == 201, sub_res.text
    sub_body = sub_res.json()
    assert "ABNORMAL_MILEAGE" in sub_body["audit_flags"]
    expected_excess = round((52.0 - 34.0) * (4850.0 / 52.0))
    assert sub_body["rupee_impact_inr"] == expected_excess
    assert "136 km" in sub_body["explanation"]
    assert wa_bg_mock.call_count == 1

    # End-to-End Today Feed check
    feed_res = client.get("/api/v1/owner/today-feed", headers=data["owner_headers"])
    assert feed_res.status_code == 200
    cards = feed_res.json()["action_cards"]
    assert len(cards) == 1
    assert cards[0]["card_type"] == "FUEL_LEAK"
    assert cards[0]["rupee_impact"] == expected_excess
    assert "136 km" in cards[0]["explanation"]

    # Holding the flagged FUEL_LEAK increments leaks_caught_mtd_inr
    with patch("services.approval_queue_service.emit_ws_room_event", new=AsyncMock()):
        hold_res = client.post(
            f"/api/v1/owner/approvals/{cards[0]['id']}/resolve",
            headers=data["owner_headers"],
            json={"decision": "HOLD"},
        )
    assert hold_res.status_code == 200

    feed_after = client.get("/api/v1/owner/today-feed", headers=data["owner_headers"])
    assert feed_after.status_code == 200
    assert feed_after.json()["summary"]["leaks_caught_mtd_inr"] == expected_excess
    assert feed_after.json()["action_cards"] == []


@pytest.mark.asyncio
async def test_location_mismatch_via_fastag_and_graceful_degradation(client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_ENABLED", True)
    monkeypatch.setattr(settings, "FASTAG_ENABLED", True)
    data = await _seed_fleet(db_session, suffix="loc")
    now = datetime.now(timezone.utc)

    # Seed FASTag crossing at Dehradun (~30.3165, 78.0322) within +/- 2h
    db_session.add(
        FastagTollTransaction(
            company_id=data["company_id"],
            vehicle_id=data["vehicle_id"],
            trip_id=data["trip_id"],
            plaza_code="DDN01",
            plaza_name="Lachhiwala Toll",
            plaza_lat=30.3165,
            plaza_lng=78.0322,
            toll_amount_inr=145.0,
            crossed_at=now - timedelta(minutes=30),
            external_txn_id=f"FT-{uuid.uuid4().hex[:8]}",
            reconciliation_status="MATCHED",
        )
    )
    await db_session.commit()

    # Pump ~45 km away (Haridwar/Roorkee area ~29.9457, 78.1642 is ~43 km from 30.3165, 78.0322)
    far_ext = ReceiptExtractionResult(
        vehicle_reg_raw=data["vehicle_reg"],
        amount_inr=3000.0,
        liters=32.0,
        rate_per_liter=93.75,
        occurred_at=now - timedelta(minutes=10),
        pump_name="Far Pump",
        bill_number="LOC-555",
        pump_lat=29.9457,
        pump_lng=78.1642,
    )
    wa_bg_mock = AsyncMock()
    with (
        patch.object(OpenAIProvider, "extract_structured_from_image", new=AsyncMock(return_value=far_ext)),
        patch("routers.driver_submissions.emit_ws_room_event", new=AsyncMock()),
        patch("routers.driver_submissions.dispatch_approval_alert_background", new=wa_bg_mock),
    ):
        res = client.post(
            "/api/v1/driver/submissions/receipt",
            headers={**data["driver_headers"], "Idempotency-Key": f"loc-{uuid.uuid4().hex[:8]}"},
            files={"file": ("loc.png", _make_png_bytes(color=(120, 40, 40)), "image/png")},
        )
    assert res.status_code == 201, res.text
    body = res.json()
    assert "LOCATION_MISMATCH" in body["audit_flags"]
    assert body["rupee_impact_inr"] == 3000
    assert "off verified route" in body["explanation"]
    assert wa_bg_mock.call_count == 1

    # Graceful degradation: vehicle without trip, GPS, or FASTag -> skips Checks 2 & 3 cleanly, Check 1 runs
    deg_res = await audit_fuel_receipt(
        db_session,
        data["company_id"],
        {
            "amount_inr": 2500.0,
            "liters": 25.0,
            "bill_number": "UNIQUE-NO-DATA-1",
            "occurred_at": now,
        },
        vehicle_id=data["vehicle_id"],
        trip_id=None,
    )
    assert deg_res.is_flagged is False
    assert deg_res.audit_metadata["abnormal_mileage"]["status"] == "SKIPPED_NO_DATA"
    assert deg_res.audit_metadata["location_mismatch"]["status"] == "SKIPPED_NO_DATA"


@pytest.mark.asyncio
async def test_background_task_opens_fresh_db_session(monkeypatch):
    """Verify dispatch_approval_alert_background opens and closes its own fresh DB session."""
    monkeypatch.setattr(settings, "WHATSAPP_ENABLED", True)

    uid = uuid.uuid4().hex[:8]
    async with database.async_session_factory() as session:
        comp = Company(
            company_name=f"BG Fleet {uid}",
            owner_name="BG Owner",
            mobile_number=f"+9198{uuid.uuid4().int % 100000000:08d}",
            status=CompanyStatus.ACTIVE,
        )
        session.add(comp)
        await session.flush()
        owner = User(
            company_id=comp.id,
            full_name="BG Owner",
            mobile_number=comp.mobile_number,
            email=f"bg_{uid}@test.local",
            password_hash=hash_password("Pass123!"),
            role=UserRole.COMPANY_ADMIN,
            is_active=True,
        )
        drv = Driver(
            company_id=comp.id,
            name="BG Driver",
            phone_number=f"+9197{uuid.uuid4().int % 100000000:08d}",
            status=DriverStatus.ACTIVE,
        )
        veh = Vehicle(
            company_id=comp.id,
            registration_number=f"UP16-BG-{uuid.uuid4().int % 9000 + 1000}",
            status=VehicleStatus.ACTIVE,
        )
        session.add_all([owner, drv, veh])
        await session.commit()
        comp_id, drv_id, veh_id = comp.id, drv.id, veh.id

    send_mock = AsyncMock(return_value="wamid.bg.1")
    with patch.object(WhatsAppService, "send_action_card_alert", new=send_mock):
        await dispatch_approval_alert_background(
            company_id=comp_id,
            approval_id=str(uuid.uuid4()),
            card_type="FUEL_LEAK",
            vehicle_id=veh_id,
            driver_id=drv_id,
            draft_payload={"rupee_impact_inr": 1500, "explanation": "Pump off route"},
        )

    assert send_mock.call_count == 1
    assert send_mock.call_args.args[1]["rupee_impact"] == 1500
    assert send_mock.call_args.args[1]["explanation"] == "Pump off route"


@pytest.mark.asyncio
async def test_zero_fastag_odometer_clean_and_abnormal_mileage(client, db_session, monkeypatch):
    """With FASTAG_ENABLED=False: clean odo delta does not flag; abnormal odo delta flags with exact rupee excess."""
    monkeypatch.setattr(settings, "FASTAG_ENABLED", False)
    monkeypatch.setattr(settings, "WHATSAPP_ENABLED", True)

    data = await _seed_fleet(db_session, suffix="odocln")
    now = datetime.now(timezone.utc)

    # Seed prior approved fill at 10,000 km
    db_session.add(
        CopilotApprovalQueueItem(
            id=uuid.uuid4(),
            company_id=data["company_id"],
            submission_type="FUEL_RECEIPT",
            status="APPROVED",
            driver_id=data["driver_id"],
            vehicle_id=data["vehicle_id"],
            trip_id=data["trip_id"],
            source_channel="DRIVER_APP_CAMERA",
            draft_payload={"amount_inr": 4000, "liters": 40.0},
            odometer_km=10000,
            idempotency_key=f"prev-odo-{uuid.uuid4().hex[:8]}",
            created_at=now - timedelta(hours=12),
        )
    )
    await db_session.commit()

    # 1. Clean receipt: odo=10400 (400 km delta at 4 km/L = 100L expected; 98L claimed) -> NOT flagged
    clean_ext = ReceiptExtractionResult(
        vehicle_reg_raw=data["vehicle_reg"],
        amount_inr=9000.0,
        liters=98.0,
        rate_per_liter=91.84,
        occurred_at=now,
        pump_name="NH-48 Clean Pump",
        bill_number="ODO-CLN-1",
    )
    clean_odo_ocr = OdometerOcrExtractionSchema(
        odometer_km=10400,
        raw_text="010400 km",
        confidence="HIGH",
    )
    wa_mock = AsyncMock()
    with (
        patch.object(
            OpenAIProvider,
            "extract_structured_from_image",
            new=AsyncMock(side_effect=[clean_ext, clean_odo_ocr]),
        ),
        patch("routers.driver_submissions.emit_ws_room_event", new=AsyncMock()),
        patch("routers.driver_submissions.dispatch_approval_alert_background", new=wa_mock),
    ):
        res_clean = client.post(
            "/api/v1/driver/submissions/receipt",
            headers={**data["driver_headers"], "Idempotency-Key": f"odo-cln-{uuid.uuid4().hex[:8]}"},
            files={
                "file": ("rcpt.png", _make_png_bytes(color=(10, 120, 10)), "image/png"),
                "odometer_image": ("odo.png", _make_png_bytes(color=(30, 30, 30)), "image/png"),
            },
        )
    assert res_clean.status_code == 201, res_clean.text
    b_clean = res_clean.json()
    assert b_clean["odometer_km"] == 10400
    assert b_clean["audit_flags"] == []
    assert b_clean["audit_metadata"]["abnormal_mileage"]["distance_source"] == "ODOMETER"
    assert b_clean["audit_metadata"]["abnormal_mileage"]["distance_km"] == 400.0
    assert b_clean["audit_metadata"]["abnormal_mileage"]["fastag_enabled"] is False
    assert wa_mock.call_count == 0

    # 2. Abnormal mileage: odo=10136 (136 km delta -> 34L expected vs 52L claimed) -> FUEL_LEAK flagged!
    abn_ext = ReceiptExtractionResult(
        vehicle_reg_raw=data["vehicle_reg"],
        amount_inr=4850.0,
        liters=52.0,
        rate_per_liter=93.27,
        occurred_at=now + timedelta(minutes=5),
        pump_name="Shady Pump",
        bill_number="ODO-ABN-2",
    )
    abn_odo_ocr = OdometerOcrExtractionSchema(
        odometer_km=10136,
        raw_text="10136",
        confidence="HIGH",
    )
    wa_mock_2 = AsyncMock()
    with (
        patch.object(
            OpenAIProvider,
            "extract_structured_from_image",
            new=AsyncMock(side_effect=[abn_ext, abn_odo_ocr]),
        ),
        patch("routers.driver_submissions.emit_ws_room_event", new=AsyncMock()),
        patch("routers.driver_submissions.dispatch_approval_alert_background", new=wa_mock_2),
    ):
        res_abn = client.post(
            "/api/v1/driver/submissions/receipt",
            headers={**data["driver_headers"], "Idempotency-Key": f"odo-abn-{uuid.uuid4().hex[:8]}"},
            files={
                "file": ("rcpt2.png", _make_png_bytes(color=(210, 40, 40)), "image/png"),
                "odometer_image": ("odo2.png", _make_png_bytes(color=(90, 90, 90)), "image/png"),
            },
        )
    assert res_abn.status_code == 201, res_abn.text
    b_abn = res_abn.json()
    assert "ABNORMAL_MILEAGE" in b_abn["audit_flags"]
    assert b_abn["audit_metadata"]["abnormal_mileage"]["distance_source"] == "ODOMETER"
    assert b_abn["audit_metadata"]["abnormal_mileage"]["distance_km"] == 136.0
    expected_excess = int(round((52.0 - 34.0) * (4850.0 / 52.0)))
    assert b_abn["rupee_impact_inr"] == expected_excess
    assert wa_mock_2.call_count == 1
    assert wa_mock_2.call_args.kwargs["card_type"] == "FUEL_LEAK"


@pytest.mark.asyncio
async def test_zero_fastag_odometer_duplicate_photo_rollback_and_blurry_fallback(
    client, db_session, monkeypatch
):
    """Verify ODOMETER_DUPLICATE_PHOTO, ODOMETER_ROLLBACK, capture-time GPS LOCATION_MISMATCH, and UNREADABLE fallback."""
    monkeypatch.setattr(settings, "FASTAG_ENABLED", False)
    monkeypatch.setattr(settings, "WHATSAPP_ENABLED", True)

    data = await _seed_fleet(db_session, suffix="odotmp")
    now = datetime.now(timezone.utc)

    # Seed approved fill at 25,000 km
    db_session.add(
        CopilotApprovalQueueItem(
            id=uuid.uuid4(),
            company_id=data["company_id"],
            submission_type="FUEL_RECEIPT",
            status="APPROVED",
            driver_id=data["driver_id"],
            vehicle_id=data["vehicle_id"],
            trip_id=data["trip_id"],
            source_channel="DRIVER_APP_CAMERA",
            draft_payload={"amount_inr": 3500, "liters": 35.0},
            odometer_km=25000,
            idempotency_key=f"prev-tmp-{uuid.uuid4().hex[:8]}",
            created_at=now - timedelta(hours=10),
        )
    )
    await db_session.commit()

    shared_odo_bytes = _make_png_bytes(color=(11, 22, 33))

    # 1. Blurry odometer photo (UNREADABLE OCR) + manual fallback 25500 + capture GPS (Dehradun) vs Far Pump (Haridwar)
    blurry_ext = ReceiptExtractionResult(
        vehicle_reg_raw=data["vehicle_reg"],
        amount_inr=4500.0,
        liters=50.0,
        rate_per_liter=90.0,
        occurred_at=now,
        pump_name="Remote Pump",
        bill_number="BLUR-1",
        pump_lat=29.9457,
        pump_lng=78.1642,
    )
    blurry_odo = OdometerOcrExtractionSchema(odometer_km=None, raw_text="###", confidence="UNREADABLE")
    with (
        patch.object(
            OpenAIProvider,
            "extract_structured_from_image",
            new=AsyncMock(side_effect=[blurry_ext, blurry_odo]),
        ),
        patch("routers.driver_submissions.emit_ws_room_event", new=AsyncMock()),
        patch("routers.driver_submissions.dispatch_approval_alert_background", new=AsyncMock()),
    ):
        res1 = client.post(
            "/api/v1/driver/submissions/receipt",
            headers={**data["driver_headers"], "Idempotency-Key": f"blur-{uuid.uuid4().hex[:8]}"},
            data={
                "odometer_km_manual": "25500",
                "captured_lat": "30.3165",
                "captured_lng": "78.0322",
                "captured_at": now.isoformat(),
            },
            files={
                "file": ("rcpt_blur.png", _make_png_bytes(color=(12, 34, 56)), "image/png"),
                "odometer_image": ("odo_blur.png", shared_odo_bytes, "image/png"),
            },
        )
    assert res1.status_code == 201, res1.text
    b1 = res1.json()
    assert b1["odometer_km"] == 25500
    assert b1["draft_payload"]["odometer_ocr_status"] == "UNREADABLE"
    assert "LOCATION_MISMATCH" in b1["audit_flags"]
    assert b1["audit_metadata"]["location_mismatch"]["nearest_source"] == "CAPTURE_GPS"

    # 2. Reused odometer photo + odometer rollback (24900 <= 25000)
    rollback_ext = ReceiptExtractionResult(
        vehicle_reg_raw=data["vehicle_reg"],
        amount_inr=3000.0,
        liters=32.0,
        rate_per_liter=93.75,
        occurred_at=now + timedelta(minutes=10),
        pump_name="Another Pump",
        bill_number="RBK-2",
    )
    rollback_odo = OdometerOcrExtractionSchema(odometer_km=24900, raw_text="24900", confidence="HIGH")
    with (
        patch.object(
            OpenAIProvider,
            "extract_structured_from_image",
            new=AsyncMock(side_effect=[rollback_ext, rollback_odo]),
        ),
        patch("routers.driver_submissions.emit_ws_room_event", new=AsyncMock()),
        patch("routers.driver_submissions.dispatch_approval_alert_background", new=AsyncMock()),
    ):
        res2 = client.post(
            "/api/v1/driver/submissions/receipt",
            headers={**data["driver_headers"], "Idempotency-Key": f"rbk-{uuid.uuid4().hex[:8]}"},
            files={
                "file": ("rcpt_rbk.png", _make_png_bytes(color=(99, 88, 77)), "image/png"),
                "odometer_image": ("odo_reused.png", shared_odo_bytes, "image/png"),
            },
        )
    assert res2.status_code == 201, res2.text
    b2 = res2.json()
    assert "DUPLICATE_BILL" in b2["audit_flags"]
    assert "ODOMETER_DUPLICATE_PHOTO" in b2["audit_flags"]
    assert "ODOMETER_ROLLBACK" in b2["audit_flags"]
    assert "reused from an earlier bill" in b2["explanation"]
    assert "not greater than previous fill" in b2["explanation"]
