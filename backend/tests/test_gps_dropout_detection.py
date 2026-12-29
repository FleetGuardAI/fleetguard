"""
Tests for GpsDropoutService (Conditions A, B, C, D) & Today Feed integration:
1. Short daytime halt (2 hours, same spot) -> NOT flagged.
2. Nighttime sleep halt (6 hours between 11 PM - 5 AM IST, same spot) -> NOT flagged.
3. Long daytime stagnant halt (4.5 hours within 200 m, no FASTag) ->
   Flagged with trigger_reason="STAGNANT_HALT" and "Stopped" pill.
4. Extended dark truck (5.5 hours silent daytime, no FASTag) ->
   Flagged with trigger_reason="DARK_TRUCK" and "GPS Offline" pill.
5. Priority check: silent GPS + FASTag toll at 2 hours ->
   SILENT_WITH_TOLL wins immediately rather than waiting 5 hours.
6. 6-hour cooldown after acknowledgement via today-feed resolve endpoint.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from config import settings

from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.driver_domain import Driver, DriverStatus
from models.location_tracking import LocationSource, VehicleLocation
from models.trip_domain import Trip, TripStatus
from models.ulip import FastagTollTransaction
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from services.gps_dropout_service import IST_TZ, evaluate_trip_gps_dropout
from utils.security import create_access_token, hash_password


async def _seed_trip(
    db_session,
    *,
    suffix: str,
    trip_start: datetime,
):
    now = datetime.now(timezone.utc)
    comp = Company(
        company_name=f"GPS Fleet {suffix}",
        owner_name=f"Owner {suffix}",
        mobile_number=f"+9198{uuid.uuid4().int % 100000000:08d}",
        email=f"gps_{suffix}_{uuid.uuid4().hex[:6]}@gps.test",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()

    owner = User(
        company_id=comp.id,
        full_name=f"Owner {suffix}",
        mobile_number=comp.mobile_number,
        email=f"gps_own_{suffix}_{uuid.uuid4().hex[:6]}@gps.test",
        password_hash=hash_password("Pass123!"),
        role=UserRole.COMPANY_ADMIN,
        user_type="OWNER",
        allowed_platforms=["OWNER_WEB", "OWNER_APP"],
        is_active=True,
    )
    db_session.add(owner)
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
        name=f"Suresh {suffix}",
        phone_number=f"+9197{uuid.uuid4().int % 100000000:08d}",
        status=DriverStatus.ACTIVE,
    )
    vehicle = Vehicle(
        company_id=comp.id,
        registration_number=f"HR55-GP-{uuid.uuid4().int % 9000 + 1000}",
        make="Ashok",
        model="Captain",
        status=VehicleStatus.ACTIVE,
    )
    db_session.add_all([driver, vehicle])
    await db_session.flush()

    trip = Trip(
        trip_id=f"TRP-GP-{uuid.uuid4().hex[:6]}",
        company_id=comp.id,
        vehicle_id=vehicle.id,
        driver_id=driver.id,
        status=TripStatus.IN_PROGRESS,
        origin_location="Jaipur",
        destination_location="Delhi",
        actual_start_time=trip_start,
    )
    db_session.add(trip)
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
        "company_id": comp.id,
        "vehicle_id": vehicle.id,
        "vehicle_reg": vehicle.registration_number,
        "driver_id": driver.id,
        "driver_name": driver.name,
        "trip_id": trip.id,
        "headers": {"Authorization": f"Bearer {token}"},
    }


@pytest.mark.asyncio
async def test_short_daytime_halt_is_not_flagged(db_session):
    # 12:00 IST -> 14:00 IST (2 hours daytime halt, same spot)
    ref_now = datetime(2026, 12, 29, 14, 0, tzinfo=IST_TZ).astimezone(timezone.utc)
    data = await _seed_trip(
        db_session,
        suffix="short_day",
        trip_start=ref_now - timedelta(hours=3),
    )

    for offset_min in (120, 60, 10):
        db_session.add(
            VehicleLocation(
                vehicle_id=data["vehicle_id"],
                company_id=data["company_id"],
                latitude=28.4595,
                longitude=77.0266,
                timestamp=ref_now - timedelta(minutes=offset_min),
                source=LocationSource.PHONE_GPS,
            )
        )
    await db_session.commit()

    res = await evaluate_trip_gps_dropout(
        db_session, data["company_id"], data["trip_id"], now=ref_now
    )
    assert res.is_flagged is False
    assert res.trigger_reason is None


@pytest.mark.asyncio
async def test_nighttime_sleep_halt_is_not_flagged(db_session):
    # 23:00 IST -> 05:00 IST (6 hours overnight sleep halt, < 8h threshold)
    ref_now = datetime(2026, 12, 29, 5, 0, tzinfo=IST_TZ).astimezone(timezone.utc)
    halt_start = datetime(2026, 12, 28, 23, 0, tzinfo=IST_TZ).astimezone(timezone.utc)
    data = await _seed_trip(
        db_session,
        suffix="night_sleep",
        trip_start=halt_start - timedelta(hours=2),
    )

    for hr in (0, 2, 4, 5.8):
        db_session.add(
            VehicleLocation(
                vehicle_id=data["vehicle_id"],
                company_id=data["company_id"],
                latitude=27.8974,
                longitude=76.2842,
                timestamp=halt_start + timedelta(hours=hr),
                source=LocationSource.PHONE_GPS,
            )
        )
    await db_session.commit()

    res = await evaluate_trip_gps_dropout(
        db_session, data["company_id"], data["trip_id"], now=ref_now
    )
    assert res.is_flagged is False
    assert res.trigger_reason is None


@pytest.mark.asyncio
async def test_long_daytime_stagnant_halt_flags_and_sets_stopped_pill(client, db_session):
    # Use relative daytime IST or fixed midday? Note today-feed uses datetime.now(timezone.utc).
    # We test evaluate_trip_gps_dropout at explicit 14:30 IST AND today-feed with daytime/general check.
    # For today-feed test (which calls datetime.now(timezone.utc)), also verify direct evaluation at 14:30 IST!
    day_now = datetime(2026, 12, 29, 14, 30, tzinfo=IST_TZ).astimezone(timezone.utc)
    data = await _seed_trip(
        db_session,
        suffix="stagnant",
        trip_start=day_now - timedelta(hours=6),
    )

    # Pings over 4.5 hours (270 min) within ~50 meters, no FASTag
    pings = [
        (270, 28.5000, 77.1000),
        (180, 28.5002, 77.1001),
        (90, 28.5001, 77.1002),
        (10, 28.5003, 77.1001),
    ]
    for mins_ago, lat, lng in pings:
        db_session.add(
            VehicleLocation(
                vehicle_id=data["vehicle_id"],
                company_id=data["company_id"],
                latitude=lat,
                longitude=lng,
                timestamp=day_now - timedelta(minutes=mins_ago),
                source=LocationSource.PHONE_GPS,
            )
        )
    await db_session.commit()

    res = await evaluate_trip_gps_dropout(
        db_session, data["company_id"], data["trip_id"], now=day_now
    )
    assert res.is_flagged is True
    assert res.trigger_reason == "STAGNANT_HALT"
    assert res.status_pill == "Stopped"
    assert res.card_type == "GPS_DROPOUT"
    assert "Truck Stopped" in res.title
    assert "no toll crossings" in res.explanation

    # Now test live today-feed + 6h cooldown using real-time daytime/9h-safe halt (9h > both 4h & 8h)
    real_now = datetime.now(timezone.utc)
    data_live = await _seed_trip(
        db_session,
        suffix="stagnant_live",
        trip_start=real_now - timedelta(hours=10),
    )
    for mins_ago, lat, lng in (
        (510, 28.5000, 77.1000),
        (300, 28.5002, 77.1001),
        (120, 28.5001, 77.1002),
        (10, 28.5002, 77.1000),
    ):
        db_session.add(
            VehicleLocation(
                vehicle_id=data_live["vehicle_id"],
                company_id=data_live["company_id"],
                latitude=lat,
                longitude=lng,
                timestamp=real_now - timedelta(minutes=mins_ago),
                source=LocationSource.PHONE_GPS,
            )
        )
    await db_session.commit()

    feed_res = client.get("/api/v1/owner/today-feed", headers=data_live["headers"])
    assert feed_res.status_code == 200, feed_res.text
    feed = feed_res.json()

    gps_cards = [c for c in feed["action_cards"] if c["card_type"] == "GPS_DROPOUT"]
    assert len(gps_cards) == 1
    assert gps_cards[0]["id"] == f"gps_dropout:{data_live['trip_id']}:STAGNANT_HALT"
    assert feed["active_trips_preview"][0]["status_pill"] == "Stopped"

    # Dismiss applies 6h cooldown
    ack_res = client.post(
        f"/api/v1/owner/approvals/{gps_cards[0]['id']}/resolve",
        headers=data_live["headers"],
        json={"decision": "ACKNOWLEDGE"},
    )
    assert ack_res.status_code == 200

    feed_after = client.get("/api/v1/owner/today-feed", headers=data_live["headers"])
    assert feed_after.status_code == 200
    assert feed_after.json()["action_cards"] == []
    assert feed_after.json()["active_trips_preview"][0]["status_pill"] == "Stopped"


@pytest.mark.asyncio
async def test_extended_dark_truck_flags_with_gps_offline_pill(client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "FASTAG_ENABLED", True)
    day_now = datetime(2026, 12, 29, 15, 30, tzinfo=IST_TZ).astimezone(timezone.utc)
    data = await _seed_trip(
        db_session,
        suffix="dark",
        trip_start=day_now - timedelta(hours=7),
    )

    # Last valid ping was 5.5 hours (330 min) ago; also a bogus (0, 0) ping that must be ignored
    db_session.add_all([
        VehicleLocation(
            vehicle_id=data["vehicle_id"],
            company_id=data["company_id"],
            latitude=28.6139,
            longitude=77.2090,
            timestamp=day_now - timedelta(minutes=330),
            source=LocationSource.PHONE_GPS,
        ),
        VehicleLocation(
            vehicle_id=data["vehicle_id"],
            company_id=data["company_id"],
            latitude=0.0,
            longitude=0.0,
            timestamp=day_now - timedelta(minutes=15),
            source=LocationSource.PHONE_GPS,
        ),
    ])
    await db_session.commit()

    res = await evaluate_trip_gps_dropout(
        db_session, data["company_id"], data["trip_id"], now=day_now
    )
    assert res.is_flagged is True
    assert res.trigger_reason == "DARK_TRUCK"
    assert res.status_pill == "GPS Offline"
    assert "No Signal" in res.title

    # Also verify live today-feed pill when silent > 9h (exceeds both day and night thresholds)
    real_now = datetime.now(timezone.utc)
    data_live = await _seed_trip(
        db_session,
        suffix="dark_live",
        trip_start=real_now - timedelta(hours=10),
    )
    await db_session.commit()

    feed_res = client.get("/api/v1/owner/today-feed", headers=data_live["headers"])
    assert feed_res.status_code == 200
    feed = feed_res.json()
    assert any(
        c["id"] == f"gps_dropout:{data_live['trip_id']}:DARK_TRUCK"
        for c in feed["action_cards"]
    )
    assert feed["active_trips_preview"][0]["status_pill"] == "GPS Offline"


@pytest.mark.asyncio
async def test_priority_silent_with_toll_wins_at_2_hours(db_session, monkeypatch):
    monkeypatch.setattr(settings, "FASTAG_ENABLED", True)
    day_now = datetime(2026, 12, 29, 13, 0, tzinfo=IST_TZ).astimezone(timezone.utc)
    data = await _seed_trip(
        db_session,
        suffix="prio",
        trip_start=day_now - timedelta(hours=4),
    )

    # Last GPS ping was 2 hours ago, FASTag toll crossed 30 minutes ago
    db_session.add(
        VehicleLocation(
            vehicle_id=data["vehicle_id"],
            company_id=data["company_id"],
            latitude=28.1000,
            longitude=76.9000,
            timestamp=day_now - timedelta(hours=2),
            source=LocationSource.PHONE_GPS,
        )
    )
    db_session.add(
        FastagTollTransaction(
            company_id=data["company_id"],
            vehicle_id=data["vehicle_id"],
            trip_id=data["trip_id"],
            plaza_code="KMP01",
            plaza_name="Kherki Daula Toll",
            plaza_lat=28.3970,
            plaza_lng=76.9830,
            toll_amount_inr=160.0,
            crossed_at=day_now - timedelta(minutes=30),
            external_txn_id=f"FT-PRIO-{uuid.uuid4().hex[:8]}",
            reconciliation_status="MATCHED",
        )
    )
    await db_session.commit()

    res = await evaluate_trip_gps_dropout(
        db_session, data["company_id"], data["trip_id"], now=day_now
    )
    assert res.is_flagged is True
    assert res.trigger_reason == "SILENT_WITH_TOLL"
    assert res.status_pill == "GPS Offline"
    assert "Kherki Daula Toll" in res.explanation


@pytest.mark.asyncio
async def test_zero_fastag_daytime_silence_flags_and_skips_fastag_queries(
    client, db_session, monkeypatch
):
    """With FASTAG_ENABLED=False: zero FASTag queries run; 3h daytime silence flags SILENT_NO_PING with GPS Offline pill."""
    monkeypatch.setattr(settings, "FASTAG_ENABLED", False)
    day_now = datetime(2026, 12, 29, 14, 0, tzinfo=IST_TZ).astimezone(timezone.utc)
    data = await _seed_trip(
        db_session,
        suffix="zft_day",
        trip_start=day_now - timedelta(hours=5),
    )
    db_session.add(
        VehicleLocation(
            vehicle_id=data["vehicle_id"],
            company_id=data["company_id"],
            latitude=28.6139,
            longitude=77.2090,
            timestamp=day_now - timedelta(hours=3),
            source=LocationSource.PHONE_GPS,
        )
    )
    await db_session.commit()

    with patch(
        "services.gps_dropout_service._fetch_trip_tolls",
        side_effect=AssertionError("FASTag query should not be called when FASTAG_ENABLED=False"),
    ):
        res = await evaluate_trip_gps_dropout(
            db_session, data["company_id"], data["trip_id"], now=day_now
        )
    assert res.is_flagged is True
    assert res.trigger_reason == "SILENT_NO_PING"
    assert res.status_pill == "GPS Offline"
    assert res.audit_metadata["fastag_enabled"] is False
    assert "has not sent a valid location ping" in res.explanation

    # Verify Today Feed exposes SILENT_NO_PING & GPS Offline pill for live 3h daytime silence
    # (when test runs regardless of clock, test directly via today-feed on 10h silent trip when FASTAG_ENABLED=False)
    real_now = datetime.now(timezone.utc)
    data_live = await _seed_trip(
        db_session,
        suffix="zft_live",
        trip_start=real_now - timedelta(hours=10),
    )
    await db_session.commit()

    feed_res = client.get("/api/v1/owner/today-feed", headers=data_live["headers"])
    assert feed_res.status_code == 200
    feed = feed_res.json()
    assert any(
        c["id"] == f"gps_dropout:{data_live['trip_id']}:SILENT_NO_PING"
        for c in feed["action_cards"]
    )
    assert feed["active_trips_preview"][0]["status_pill"] == "GPS Offline"


@pytest.mark.asyncio
async def test_zero_fastag_overnight_5h_silence_not_flagged_and_stagnant_halt_flagged(
    db_session, monkeypatch
):
    """With FASTAG_ENABLED=False: 5h overnight silence (11 PM-4 AM IST) NOT flagged; 4.5h daytime halt -> STAGNANT_HALT."""
    monkeypatch.setattr(settings, "FASTAG_ENABLED", False)

    # 11:00 PM IST -> 04:00 AM IST next day (5 hours overnight)
    night_end = datetime(2026, 12, 30, 4, 0, tzinfo=IST_TZ).astimezone(timezone.utc)
    data_night = await _seed_trip(
        db_session,
        suffix="zft_night",
        trip_start=night_end - timedelta(hours=6),
    )
    db_session.add(
        VehicleLocation(
            vehicle_id=data_night["vehicle_id"],
            company_id=data_night["company_id"],
            latitude=28.5000,
            longitude=77.1000,
            timestamp=night_end - timedelta(hours=5),
            source=LocationSource.PHONE_GPS,
        )
    )
    await db_session.commit()

    res_night = await evaluate_trip_gps_dropout(
        db_session, data_night["company_id"], data_night["trip_id"], now=night_end
    )
    assert res_night.is_flagged is False

    # 4.5h daytime stagnant halt with FASTAG_ENABLED=False
    day_now = datetime(2026, 12, 29, 16, 0, tzinfo=IST_TZ).astimezone(timezone.utc)
    data_halt = await _seed_trip(
        db_session,
        suffix="zft_halt",
        trip_start=day_now - timedelta(hours=6),
    )
    for mins_ago, offset in [(270, 0.0), (180, 0.0002), (90, 0.0003), (20, 0.0001)]:
        db_session.add(
            VehicleLocation(
                vehicle_id=data_halt["vehicle_id"],
                company_id=data_halt["company_id"],
                latitude=28.4595 + offset,
                longitude=77.0266 + offset,
                timestamp=day_now - timedelta(minutes=mins_ago),
                source=LocationSource.PHONE_GPS,
            )
        )
    await db_session.commit()

    res_halt = await evaluate_trip_gps_dropout(
        db_session, data_halt["company_id"], data_halt["trip_id"], now=day_now
    )
    assert res_halt.is_flagged is True
    assert res_halt.trigger_reason == "STAGNANT_HALT"
    assert res_halt.status_pill == "Stopped"
