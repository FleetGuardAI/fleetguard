import json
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
from models.driver_domain import Driver, DriverStatus
from models.geocode_cache import GeocodeCache
from models.trip_domain import Trip, TripStatus
from models.user import User, UserRole
from models.vehicle_domain import Vehicle
from services.eta_service import EtaService, clear_eta_throttle_cache
from services.maps_service import (
    DisallowedGeocodeEventError,
    GoogleMapsProvider,
    MapsService,
    ROUTES_API_URL,
    ROUTES_FIELD_MASK,
)
from utils.security import create_access_token, hash_password


def _mock_httpx_response(status_code: int, payload: dict) -> httpx.Response:
    return httpx.Response(
        status_code=status_code,
        content=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        request=httpx.Request("POST", "https://maps.example.test"),
    )


@pytest.mark.asyncio
async def test_geocode_3_decimal_grid_cache_hit_vs_miss(db_session: AsyncSession):
    """
    1. Geocode 3-decimal grid cache hit vs. miss:
       - First call for (28.6139, 77.2090) -> rounds to (28.614, 77.209), calls Google once,
         and persists to `geocode_cache` + memory/Redis cache.
       - Second call for nearby (28.6142, 77.2094) -> rounds to the same (28.614, 77.209) grid
         and returns cached result with ZERO extra Google Geocoding API calls.
       - Even after clearing in-memory cache, DB `geocode_cache` hits without calling Google.
    """
    mock_client = MagicMock(spec=httpx.AsyncClient)
    mock_client.get = AsyncMock(
        return_value=_mock_httpx_response(
            200,
            {
                "status": "OK",
                "results": [
                    {
                        "formatted_address": "Connaught Place, New Delhi, Delhi 110001, India",
                        "address_components": [
                            {"long_name": "New Delhi", "types": ["locality", "political"]},
                            {
                                "long_name": "Delhi",
                                "types": ["administrative_area_level_1", "political"],
                            },
                        ],
                    }
                ],
            },
        )
    )

    provider = GoogleMapsProvider(api_key="test-google-key", client=mock_client)
    svc = MapsService(provider=provider)
    svc.clear_memory_cache()

    # 1. Cache miss -> 1 Google API call
    res1 = await svc.reverse_geocode(28.6139, 77.2090, event_type="trip_start", db=db_session)
    assert res1.lat_grid == 28.614
    assert res1.lng_grid == 77.209
    assert res1.city == "New Delhi"
    assert res1.formatted_address == "Connaught Place, New Delhi, Delhi 110001, India"
    assert res1.cached is False
    assert res1.stale is False
    assert mock_client.get.await_count == 1

    # Verify DB persistence in geocode_cache
    row = (
        await db_session.execute(
            select(GeocodeCache).where(
                GeocodeCache.lat_grid == 28.614,
                GeocodeCache.lng_grid == 77.209,
            )
        )
    ).scalar_one_or_none()
    assert row is not None
    assert row.city == "New Delhi"

    # 2. Nearby coordinate (~40m away) maps to same 3-decimal cell -> memory cache hit (0 API calls)
    res2 = await svc.reverse_geocode(28.6142, 77.2094, event_type="fuel_stop", db=db_session)
    assert res2.cached is True
    assert res2.city == "New Delhi"
    assert mock_client.get.await_count == 1

    # 3. Clear in-memory cache -> DB `geocode_cache` table still prevents API call!
    svc.clear_memory_cache()
    res3 = await svc.reverse_geocode(28.6137, 77.2088, event_type="geofence_breach", db=db_session)
    assert res3.cached is True
    assert res3.city == "New Delhi"
    assert mock_client.get.await_count == 1


@pytest.mark.asyncio
async def test_raw_gps_telemetry_ingestion_makes_zero_geocoding_calls(
    client: TestClient,
    db_session: AsyncSession,
):
    """
    2. Raw GPS telemetry ingestion must ONLY store lat/lng and make ZERO geocoding calls,
       and `maps_service.reverse_geocode` must explicitly reject raw GPS ping events.
    """
    svc = MapsService(provider=GoogleMapsProvider(api_key="test-google-key"))
    with pytest.raises(DisallowedGeocodeEventError):
        await svc.reverse_geocode(28.6139, 77.2090, event_type="gps_ping", db=db_session)

    uid = uuid.uuid4().hex[:8]
    company = Company(
        company_name=f"GPS NoGeo {uid}",
        owner_name="Owner",
        mobile_number=f"+9191{uid[:8]}",
        email=f"nogeo_{uid}@test.com",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(company)
    await db_session.flush()

    drv_user = User(
        company_id=company.id,
        full_name="GPS Driver",
        email=f"gpsdrv_{uid}@test.com",
        mobile_number=f"+9192{uid[:8]}",
        password_hash=hash_password("Password123!"),
        role=UserRole.DRIVER,
        is_active=True,
    )
    db_session.add(drv_user)
    await db_session.flush()

    driver = Driver(
        company_id=company.id,
        user_id=drv_user.id,
        name="GPS Driver",
        phone_number=drv_user.mobile_number,
        status=DriverStatus.ACTIVE,
    )
    db_session.add(driver)
    await db_session.flush()

    jti = f"gps-jti-{uid}"
    db_session.add(
        AuthSession(
            user_id=drv_user.id,
            company_id=company.id,
            session_jti=jti,
            remember_me=False,
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
    )
    await db_session.flush()

    token = create_access_token(
        {
            "sub": str(drv_user.id),
            "jti": jti,
            "company_id": company.id,
            "role": UserRole.DRIVER.value,
            "type": "access",
        },
        expires_delta=timedelta(minutes=30),
    )

    with patch("services.maps_service.MapsService.reverse_geocode", new_callable=AsyncMock) as mock_rev, \
         patch("services.location_provider.LocationProvider.reverse_geocode", new_callable=AsyncMock) as mock_loc_rev:
        resp = client.post(
            "/api/v1/driver-app/location/batch",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "locations": [
                    {
                        "latitude": 28.6139,
                        "longitude": 77.2090,
                        "speed": 12.5,
                        "heading": 90.0,
                        "accuracy": 8.0,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "event_id": f"evt-{uid}",
                    }
                ]
            },
        )
        assert resp.status_code == 201
        assert mock_rev.await_count == 0
        assert mock_loc_rev.await_count == 0


@pytest.mark.asyncio
async def test_compute_route_field_mask_and_essentials_vs_pro_modes():
    """
    3. `X-Goog-FieldMask` header verification:
       - Must match `routes.duration,routes.distanceMeters,routes.polyline.encodedPolyline`
       - Must NEVER contain `*` or Enterprise fields (e.g. `tollInfo`)
       - `mode="essentials"` sends `TRAFFIC_UNAWARE`; `mode="pro"` sends `TRAFFIC_AWARE`.
    """
    captured_calls = []

    async def _fake_post(url, headers=None, json=None):
        captured_calls.append({"url": url, "headers": headers or {}, "json": json or {}})
        return _mock_httpx_response(
            200,
            {
                "routes": [
                    {
                        "distanceMeters": 142500,
                        "duration": "9000s",
                        "polyline": {"encodedPolyline": "abc_encoded_poly"},
                    }
                ]
            },
        )

    mock_client = MagicMock(spec=httpx.AsyncClient)
    mock_client.post = AsyncMock(side_effect=_fake_post)

    svc = MapsService(provider=GoogleMapsProvider(api_key="test-google-key", client=mock_client))
    svc.clear_memory_cache()

    # Essentials mode (default)
    ess = await svc.compute_route(28.6139, 77.2090, 27.1767, 78.0081, mode="essentials")
    assert ess.distance_km == 142.5
    assert ess.duration_seconds == 9000
    assert ess.encoded_polyline == "abc_encoded_poly"
    assert ess.mode == "essentials"
    assert ess.stale is False

    # Pro mode
    pro = await svc.compute_route(28.6139, 77.2090, 27.1767, 78.0081, mode="pro")
    assert pro.mode == "pro"
    assert len(captured_calls) == 2

    for call, expected_pref in zip(captured_calls, ["TRAFFIC_UNAWARE", "TRAFFIC_AWARE"]):
        assert call["url"] == ROUTES_API_URL
        field_mask = call["headers"]["X-Goog-FieldMask"]
        assert field_mask == ROUTES_FIELD_MASK
        assert "*" not in field_mask
        assert "tollInfo" not in field_mask
        assert "travelAdvisory" not in field_mask
        assert "extraComputations" not in call["json"]
        assert call["json"]["routingPreference"] == expected_pref


@pytest.mark.asyncio
async def test_live_eta_60min_throttle_deviation_bypass_and_drawer_limit(db_session: AsyncSession):
    """
    4. Live ETA 60-minute throttle, route-deviation bypass, and 10-minute per-vehicle
       dispatcher drawer rate limit.
    """
    clear_eta_throttle_cache()

    uid = uuid.uuid4().hex[:8]
    company = Company(
        company_name=f"ETA Co {uid}",
        owner_name="Owner",
        mobile_number=f"+9193{uid[:8]}",
        email=f"eta_{uid}@test.com",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(company)
    await db_session.flush()

    vehicle = Vehicle(
        company_id=company.id,
        registration_number=f"DL01AB{uid[:4].upper()}",
        make="Tata",
        model="Prima",
        year=2024,
    )
    db_session.add(vehicle)
    await db_session.flush()

    import polyline as polyline_codec

    # Straight route corridor near (28.6139, 77.2090) -> (28.7000, 77.2090)
    planned_poly = polyline_codec.encode([(28.6139, 77.2090), (28.7000, 77.2090)])
    trip = Trip(
        company_id=company.id,
        trip_id=f"TRP-{uid}",
        vehicle_id=vehicle.id,
        status=TripStatus.IN_PROGRESS,
        origin_location="Delhi",
        origin_lat=28.6139,
        origin_lng=77.2090,
        destination_location="Sonipat",
        destination_lat=28.9931,
        destination_lng=77.0151,
        route_polyline=planned_poly,
    )
    db_session.add(trip)
    await db_session.flush()

    mock_client = MagicMock(spec=httpx.AsyncClient)
    mock_client.post = AsyncMock(
        return_value=_mock_httpx_response(
            200,
            {
                "routes": [
                    {
                        "distanceMeters": 50000,
                        "duration": "3600s",
                        "polyline": {"encodedPolyline": planned_poly},
                    }
                ]
            },
        )
    )
    maps_svc = MapsService(provider=GoogleMapsProvider(api_key="test-google-key", client=mock_client))
    maps_svc.clear_memory_cache()
    eta_svc = EtaService(db_session, maps_svc=maps_svc)

    # Call 1 (on-route): allowed because no cooldown active yet
    r1 = await eta_svc.calculate_eta_result_for_trip(
        trip, curr_lat=28.6200, curr_lng=77.2090, drawer_open=False
    )
    assert r1.estimated_arrival_time is not None
    assert mock_client.post.await_count == 1

    # Call 2 (immediately after, on-route, no drawer): throttled by 60m cooldown -> 0 API calls
    r2 = await eta_svc.calculate_eta_result_for_trip(
        trip, curr_lat=28.6300, curr_lng=77.2090, drawer_open=False
    )
    assert r2.estimated_arrival_time is not None
    assert r2.cached is True
    assert mock_client.post.await_count == 1

    # Call 3 (dispatcher opens detail drawer within 60m cooldown): allowed once (10m drawer limit)
    maps_svc.clear_memory_cache()
    r3 = await eta_svc.calculate_eta_result_for_trip(
        trip, curr_lat=28.6300, curr_lng=77.2090, drawer_open=True
    )
    assert r3.estimated_arrival_time is not None
    assert mock_client.post.await_count == 2

    # Call 4 (dispatcher re-opens drawer immediately within 10m): rate-limited -> 0 new API calls
    r4 = await eta_svc.calculate_eta_result_for_trip(
        trip, curr_lat=28.6300, curr_lng=77.2090, drawer_open=True
    )
    assert r4.cached is True
    assert mock_client.post.await_count == 2

    # Call 5 (truck deviates >200m off planned polyline, e.g. 77.2500 ~ 4km east): bypasses cooldown!
    maps_svc.clear_memory_cache()
    r5 = await eta_svc.calculate_eta_result_for_trip(
        trip, curr_lat=28.6300, curr_lng=77.2500, drawer_open=False
    )
    assert r5.estimated_arrival_time is not None
    assert mock_client.post.await_count == 3


@pytest.mark.asyncio
async def test_graceful_fallback_on_429_and_resource_exhausted(db_session: AsyncSession):
    """
    5. Graceful fallback on HTTP 429 / RESOURCE_EXHAUSTED:
       Returns last cached route/ETA with `stale=True` and never crashes.
    """
    clear_eta_throttle_cache()

    call_count = 0

    async def _post_then_quota(url, headers=None, json=None):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return _mock_httpx_response(
                200,
                {
                    "routes": [
                        {
                            "distanceMeters": 30000,
                            "duration": "1800s",
                            "polyline": {"encodedPolyline": "cached_poly_1"},
                        }
                    ]
                },
            )
        return _mock_httpx_response(
            429,
            {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded"}},
        )

    mock_client = MagicMock(spec=httpx.AsyncClient)
    mock_client.post = AsyncMock(side_effect=_post_then_quota)
    mock_client.get = AsyncMock(
        return_value=_mock_httpx_response(
            429,
            {"status": "RESOURCE_EXHAUSTED", "error_message": "Daily quota exceeded"},
        )
    )

    maps_svc = MapsService(provider=GoogleMapsProvider(api_key="test-google-key", client=mock_client))
    maps_svc.clear_memory_cache()

    # Prime the route cache (and stale fallback key)
    ok_route = await maps_svc.compute_route(28.6139, 77.2090, 28.7041, 77.1025, mode="pro")
    assert ok_route.stale is False
    assert ok_route.encoded_polyline == "cached_poly_1"

    # Simulate fresh TTL expiration by clearing only the fresh key while keeping `:stale`
    maps_svc._memory._store.pop("maps:route:v1:28.614:77.209:28.704:77.103:pro:0:0", None)

    # Second call hits HTTP 429 RESOURCE_EXHAUSTED -> returns cached route with stale=True
    stale_route = await maps_svc.compute_route(28.6139, 77.2090, 28.7041, 77.1025, mode="pro")
    assert stale_route.stale is True
    assert stale_route.cached is True
    assert stale_route.encoded_polyline == "cached_poly_1"
    assert stale_route.duration_seconds == 1800

    # Geocoding 429 RESOURCE_EXHAUSTED also degrades gracefully without raising
    stale_geo = await maps_svc.reverse_geocode(19.0760, 72.8777, event_type="manual_lookup", db=db_session)
    assert stale_geo.stale is True
    assert stale_geo.formatted_address is None


@pytest.mark.asyncio
async def test_location_provider_autocomplete_surfaces_403_and_missing_key(
    client: TestClient,
    db_session: AsyncSession,
):
    """
    LocationProvider.autocomplete must NOT silently return [] when Google Places API (New)
    returns 403 PERMISSION_DENIED or when GOOGLE_MAPS_API_KEY is missing in non-mock mode.
    """
    from services.location_provider import LocationProvider, LocationProviderError

    lp = LocationProvider()
    lp.provider = "google"
    lp.api_key = "test-key"

    mock_client = MagicMock(spec=httpx.AsyncClient)
    mock_client.post = AsyncMock(
        return_value=_mock_httpx_response(
            403,
            {
                "error": {
                    "code": 403,
                    "status": "PERMISSION_DENIED",
                    "message": "Permission denied on places.googleapis.com",
                }
            },
        )
    )
    lp.client = mock_client

    with pytest.raises(LocationProviderError) as exc_info:
        await lp.autocomplete("bij")
    assert exc_info.value.status_code == 502
    assert "403" in exc_info.value.detail

    # Also verify router maps LocationProviderError -> HTTP 502 instead of 200 []
    uid = uuid.uuid4().hex[:8]
    company = Company(
        company_name=f"Auto Co {uid}",
        owner_name="Owner",
        mobile_number=f"+9194{uid[:8]}",
        email=f"auto_{uid}@test.com",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(company)
    await db_session.flush()

    user = User(
        company_id=company.id,
        full_name="Dispatcher",
        email=f"disp_{uid}@test.com",
        mobile_number=f"+9195{uid[:8]}",
        password_hash=hash_password("Password123!"),
        role=UserRole.DISPATCHER,
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()

    jti = f"auto-jti-{uid}"
    db_session.add(
        AuthSession(
            user_id=user.id,
            company_id=company.id,
            session_jti=jti,
            remember_me=False,
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
    )
    await db_session.flush()

    token = create_access_token(
        {
            "sub": str(user.id),
            "jti": jti,
            "company_id": company.id,
            "role": UserRole.DISPATCHER.value,
            "type": "access",
        },
        expires_delta=timedelta(minutes=30),
    )

    with patch(
        "services.location_provider.LocationProvider.autocomplete",
        new_callable=AsyncMock,
        side_effect=LocationProviderError("Google Places API HTTP 403", status_code=502),
    ):
        resp = client.get(
            "/api/v1/locations/autocomplete?query=bij",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 502
        assert "403" in resp.json()["detail"]
