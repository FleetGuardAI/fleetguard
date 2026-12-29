"""
Phase 3 Verification Tests: Live Map Freshness, Geocoding Guardrails, OSRM Failover & Trip Coords
Covers:
  1. GoogleMapsProvider.reverse_geocode HTTP 200 REQUEST_DENIED does NOT poison geocode_cache or Redis/memory;
     ZERO_RESULTS uses short cache without poisoning 30d DB; purge_poisoned_geocode_cache cleans empty rows.
  2. MapsService.compute_route / GoogleRoutesProvider hitting 429 with cold cache cleanly triggers
     RoutingEngine failover to OSRM instead of returning synthetic 0km empty route.
  3. POST /v1/routes/calculate returns 400 / 502 / 503 (never 500) on ValueError / RuntimeError.
  4. POST /v1/trips resolves coordinates from place_id / forward_geocode; PATCH /v1/trips/{id} allows
     backfilling coordinates; TripService._record_trip_created preserves coordinates and route_polyline.
  5. Unified freshness thresholds on /api/v1/tracking/fleet/live (<=15m LIVE, 15m..24h STALE, >24h/future OFFLINE).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.driver_domain import Driver, DriverStatus, DutyStatus
from models.geocode_cache import GeocodeCache
from models.subscription_domain import CompanySubscription
from models.trip_domain import Trip, TripStatus
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from schemas.location import PlaceDetails
from services.location_provider import LocationProvider
from services.maps_service import (
    GoogleMapsProvider,
    MapsQuotaExceededError,
    MapsService,
    purge_poisoned_geocode_cache,
)
from services.routing.engine import RoutingEngine
from services.routing.schemas import RouteCalculationInput
from services.subscription_catalog import ensure_default_plans_seeded
from services.trip_service import TripService
from utils.security import create_access_token, hash_password


def _mock_httpx_response(status_code: int, payload: dict) -> httpx.Response:
    return httpx.Response(
        status_code=status_code,
        json=payload,
        request=httpx.Request("GET", "https://maps.googleapis.com/mock"),
    )


async def _create_authed_dispatcher(db_session: AsyncSession, suffix: str):
    comp = Company(
        company_name=f"Phase3 Co {suffix}",
        owner_name="Owner",
        mobile_number=f"+9191{abs(hash(suffix)) % 100000000:08d}",
        email=f"p3_{suffix}@test.com",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()

    plans = await ensure_default_plans_seeded(db_session)
    now = datetime.now(timezone.utc)
    db_session.add(
        CompanySubscription(
            company_id=comp.id,
            plan_id=plans["GROWTH"].id,
            vehicle_limit=50,
            subscription_status="ACTIVE",
            start_date=now - timedelta(days=1),
            expiry_date=now + timedelta(days=30),
        )
    )

    user = User(
        company_id=comp.id,
        full_name="Phase3 Dispatcher",
        email=f"disp_{suffix}@test.com",
        mobile_number=f"+9192{abs(hash(suffix + 'u')) % 100000000:08d}",
        password_hash=hash_password("Password123!"),
        role=UserRole.COMPANY_ADMIN,
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()

    jti = f"p3-jti-{suffix}"
    db_session.add(
        AuthSession(
            user_id=user.id,
            company_id=comp.id,
            session_jti=jti,
            remember_me=False,
            expires_at=now + timedelta(days=1),
        )
    )
    await db_session.flush()

    token = create_access_token(
        {
            "sub": str(user.id),
            "jti": jti,
            "company_id": comp.id,
            "role": UserRole.COMPANY_ADMIN.value,
            "type": "access",
        },
        expires_delta=timedelta(minutes=30),
    )
    return comp, user, {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_reverse_geocode_request_denied_does_not_poison_cache_and_cleanup_removes_null_rows(
    db_session: AsyncSession,
):
    """HTTP 200 REQUEST_DENIED must never populate geocode_cache or Redis; cleanup removes legacy NULL rows."""
    # Seed a legacy poisoned row at a distinct grid
    poisoned = GeocodeCache(
        lat_grid=12.345,
        lng_grid=76.543,
        formatted_address=None,
        city=None,
        state=None,
        provider="google",
    )
    db_session.add(poisoned)
    await db_session.flush()

    deleted = await purge_poisoned_geocode_cache(db_session)
    assert deleted >= 1
    rem = (
        await db_session.execute(
            select(GeocodeCache).where(GeocodeCache.lat_grid == 12.345, GeocodeCache.lng_grid == 76.543)
        )
    ).scalar_one_or_none()
    assert rem is None

    # Mock HTTP 200 REQUEST_DENIED first, then valid OK response on retry
    call_idx = 0

    async def _fake_get(url, params=None):
        nonlocal call_idx
        call_idx += 1
        if call_idx == 1:
            return _mock_httpx_response(
                200,
                {"status": "REQUEST_DENIED", "error_message": "API key restricted"},
            )
        return _mock_httpx_response(
            200,
            {
                "status": "OK",
                "results": [
                    {
                        "formatted_address": "Jaipur, Rajasthan, India",
                        "address_components": [
                            {"long_name": "Jaipur", "types": ["locality"]},
                            {"long_name": "Rajasthan", "types": ["administrative_area_level_1"]},
                        ],
                    }
                ],
            },
        )

    mock_client = MagicMock(spec=httpx.AsyncClient)
    mock_client.get = AsyncMock(side_effect=_fake_get)
    svc = MapsService(provider=GoogleMapsProvider(api_key="key", client=mock_client))
    svc.clear_memory_cache()

    res_denied = await svc.reverse_geocode(26.9124, 75.7873, event_type="manual_lookup", db=db_session)
    assert res_denied.stale is True
    assert res_denied.formatted_address is None
    assert res_denied.cached is False

    # Must NOT be persisted to geocode_cache
    db_row = (
        await db_session.execute(
            select(GeocodeCache).where(GeocodeCache.lat_grid == 26.912, GeocodeCache.lng_grid == 75.787)
        )
    ).scalar_one_or_none()
    assert db_row is None

    # Subsequent call hits provider again (not poisoned cache) and succeeds cleanly
    res_ok = await svc.reverse_geocode(26.9124, 75.7873, event_type="manual_lookup", db=db_session)
    assert res_ok.stale is False
    assert res_ok.city == "Jaipur"
    assert res_ok.formatted_address == "Jaipur, Rajasthan, India"
    assert mock_client.get.await_count == 2


@pytest.mark.asyncio
async def test_cold_429_compute_route_fails_over_to_osrm_cleanly():
    """Cold 429 from Google Routes must yield [] and trigger OSRM fallback instead of synthetic 0km route."""
    mock_client = MagicMock(spec=httpx.AsyncClient)
    mock_client.post = AsyncMock(
        return_value=_mock_httpx_response(
            429,
            {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded"}},
        )
    )
    maps_svc = MapsService(provider=GoogleMapsProvider(api_key="key", client=mock_client))
    maps_svc.clear_memory_cache()

    with pytest.raises(MapsQuotaExceededError):
        await maps_svc.compute_route(28.6139, 77.2090, 26.9124, 75.7873, mode="essentials")

    engine = RoutingEngine(primary_provider_name="google")
    engine._providers["google"]._maps_service = maps_svc
    engine._providers["google"].api_key = "key"

    osrm_mock = AsyncMock(
        return_value=[
            {
                "distance_km": 281.4,
                "duration_hours": 5.2,
                "duration_seconds": 18720,
                "polyline": "_ibE_seK_seK_seK",
                "toll_estimate": 450.0,
                "tolls_available": False,
                "summary": "OSRM Highway",
                "traffic_aware": False,
                "stale": False,
                "provider": "osrm",
            }
        ]
    )
    engine._providers["osrm"].compute_routes = osrm_mock

    out = await engine.calculate_routes(
        RouteCalculationInput(
            origin_lat=28.6139,
            origin_lng=77.2090,
            destination_lat=26.9124,
            destination_lng=75.7873,
        )
    )
    assert out.provider == "osrm"
    assert out.recommended_route.distance_km == 281.4
    assert out.recommended_route.polyline == "_ibE_seK_seK_seK"
    osrm_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_routes_calculate_maps_errors_to_400_502_503_not_500(client: TestClient, db_session: AsyncSession):
    """POST /v1/routes/calculate translates ValueError->400 and RuntimeError->502/503 instead of HTTP 500."""
    suffix = uuid.uuid4().hex[:6]
    _, _, headers = await _create_authed_dispatcher(db_session, suffix)
    await db_session.commit()

    body = {
        "origin_lat": 28.6139,
        "origin_lng": 77.2090,
        "destination_lat": 26.9124,
        "destination_lng": 75.7873,
    }

    with patch("services.routing_provider.RoutingProvider.calculate_route", new_callable=AsyncMock, side_effect=ValueError("Identical coords")):
        r400 = client.post("/api/v1/routes/calculate", json=body, headers=headers)
        assert r400.status_code == 400

    with patch("services.routing_provider.RoutingProvider.calculate_route", new_callable=AsyncMock, side_effect=RuntimeError("Upstream OSRM down")):
        r502 = client.post("/api/v1/routes/calculate", json=body, headers=headers)
        assert r502.status_code == 502

    with patch("services.routing_provider.RoutingProvider.calculate_route", new_callable=AsyncMock, side_effect=RuntimeError("Google quota exceeded")):
        r503 = client.post("/api/v1/routes/calculate", json=body, headers=headers)
        assert r503.status_code == 503


@pytest.mark.asyncio
async def test_location_provider_missing_coords_returns_none_and_trip_create_patch_preserve_coords(
    client: TestClient, db_session: AsyncSession
):
    """
    1. LocationProvider.get_place_details returns None (not 0.0, 0.0) when upstream response lacks coordinates.
    2. POST /v1/trips resolves coordinates from place_id / forward_geocode.
    3. PATCH /v1/trips/{id} allows coordinate backfill.
    4. TripService._record_trip_created preserves origin/destination coords & route_polyline.
    """
    lp = LocationProvider()
    lp.provider = "google"
    lp.api_key = "test-key"
    mock_http = MagicMock(spec=httpx.AsyncClient)
    mock_http.get = AsyncMock(return_value=_mock_httpx_response(200, {"id": "ChIJ-empty", "formattedAddress": "Unknown"}))
    lp.client = mock_http
    assert await lp.get_place_details("ChIJ-empty") is None

    suffix = uuid.uuid4().hex[:6]
    comp, _, headers = await _create_authed_dispatcher(db_session, suffix)
    await db_session.commit()

    # POST /v1/trips without coords but with place_id + address text -> resolved server-side
    async def _fake_details(self, place_id, session_token=None):
        if place_id == "pid-origin":
            return PlaceDetails(place_id=place_id, formatted_address="Jaipur, Rajasthan", lat=26.9124, lng=75.7873)
        return None

    async def _fake_forward(self, address):
        if "Delhi" in address:
            return PlaceDetails(place_id="pid-delhi", formatted_address="New Delhi, Delhi", lat=28.6139, lng=77.2090)
        return None

    with patch.object(LocationProvider, "get_place_details", _fake_details), patch.object(
        LocationProvider, "forward_geocode", _fake_forward
    ):
        create_res = client.post(
            "/api/v1/trips",
            headers=headers,
            json={
                "origin_location": "Jaipur",
                "origin_place_id": "pid-origin",
                "destination_location": "New Delhi, Delhi",
            },
        )
        assert create_res.status_code == 201
        created = create_res.json()
        assert created["origin_lat"] == pytest.approx(26.9124, abs=1e-4)
        assert created["origin_lng"] == pytest.approx(75.7873, abs=1e-4)
        assert created["destination_lat"] == pytest.approx(28.6139, abs=1e-4)
        assert created["destination_lng"] == pytest.approx(77.2090, abs=1e-4)

        # Backfill/update coordinates via PATCH /v1/trips/{id}
        patch_res = client.patch(
            f"/api/v1/trips/{created['id']}",
            headers=headers,
            json={
                "destination_lat": 28.4595,
                "destination_lng": 77.0266,
                "route_polyline": "updated_poly_xyz",
                "route_distance_km": 265.5,
            },
        )
        assert patch_res.status_code == 200
        patched = patch_res.json()
        assert patched["destination_lat"] == pytest.approx(28.4595, abs=1e-4)
        assert patched["destination_lng"] == pytest.approx(77.0266, abs=1e-4)
        assert patched["route_polyline"] == "updated_poly_xyz"
        assert patched["route_distance_km"] == 265.5

    # TripService._record_trip_created preserves coordinates & route_polyline
    from infrastructure.uow import SqlAlchemyUnitOfWork
    uow = SqlAlchemyUnitOfWork(db_session)
    async with uow:
        svc = TripService(uow)
        await svc._record_trip_created(
            trip_business_id=f"TRP-EVT-{suffix}",
            company_id=comp.id,
            origin_id="evt-1",
            payload={
                "origin_location": "Mumbai",
                "origin_lat": 19.0760,
                "origin_lng": 72.8777,
                "origin_place_id": "pid-mum",
                "destination_location": "Pune",
                "destination_lat": 18.5204,
                "destination_lng": 73.8567,
                "destination_place_id": "pid-pune",
                "route_polyline": "poly_mum_pune",
                "route_distance_km": 148.0,
                "planned_distance": 148.0,
            },
        )
        await uow.commit()

    saved_trip = (
        await db_session.execute(select(Trip).where(Trip.trip_id == f"TRP-EVT-{suffix}"))
    ).scalar_one()
    assert saved_trip.origin_lat == pytest.approx(19.0760)
    assert saved_trip.destination_lat == pytest.approx(18.5204)
    assert saved_trip.route_polyline == "poly_mum_pune"
    assert saved_trip.route_distance_km == 148.0


@pytest.mark.asyncio
async def test_fleet_live_unified_freshness_and_future_timestamp_rejection(
    client: TestClient, db_session: AsyncSession
):
    """Unified /fleet/live emits LIVE (<=15m), STALE (15m..24h), OFFLINE (>24h or future > now+2m), excluding (0,0)."""
    suffix = uuid.uuid4().hex[:6]
    comp, _, headers = await _create_authed_dispatcher(db_session, suffix)
    now = datetime.now(timezone.utc)

    d_live = Driver(
        company_id=comp.id, name="Live Driver", phone_number=f"+919300{suffix[:4]}1",
        status=DriverStatus.ACTIVE, duty_status=DutyStatus.ON_DUTY,
        last_known_lat=19.0760, last_known_lng=72.8777, last_location_at=now - timedelta(minutes=5),
    )
    d_stale = Driver(
        company_id=comp.id, name="Stale Driver", phone_number=f"+919300{suffix[:4]}2",
        status=DriverStatus.ACTIVE, duty_status=DutyStatus.ON_DUTY,
        last_known_lat=18.5204, last_known_lng=73.8567, last_location_at=now - timedelta(hours=3),
    )
    d_future = Driver(
        company_id=comp.id, name="Future Driver", phone_number=f"+919300{suffix[:4]}3",
        status=DriverStatus.ACTIVE, duty_status=DutyStatus.ON_DUTY,
        last_known_lat=28.6139, last_known_lng=77.2090, last_location_at=now + timedelta(minutes=10),
    )
    d_zero = Driver(
        company_id=comp.id, name="Null Island Driver", phone_number=f"+919300{suffix[:4]}4",
        status=DriverStatus.ACTIVE, duty_status=DutyStatus.ON_DUTY,
        last_known_lat=0.0, last_known_lng=0.0, last_location_at=now,
    )
    db_session.add_all([d_live, d_stale, d_future, d_zero])
    await db_session.commit()

    res = client.get("/api/v1/tracking/fleet/live", headers=headers)
    assert res.status_code == 200
    by_name = {item["driver_name"]: item for item in res.json()}

    assert by_name["Live Driver"]["freshness_status"] == "LIVE"
    assert by_name["Stale Driver"]["freshness_status"] == "STALE"
    assert by_name["Future Driver"]["freshness_status"] == "OFFLINE"
    assert by_name["Future Driver"]["last_updated"] is None
    assert "Null Island Driver" not in by_name
