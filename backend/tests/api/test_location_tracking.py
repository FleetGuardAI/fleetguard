import pytest
from datetime import datetime, timezone, timedelta
from models.user import User, UserRole
from models.company import Company
from models.driver_domain import Driver, DriverStatus, DutyStatus
from models.vehicle_domain import Vehicle, VehicleStatus
from models.trip_domain import Trip, TripStatus
from models.location_tracking import DriverLocation, LocationSource
from services.auth_service import get_current_user


@pytest.fixture
def mock_owner_user():
    return User(
        id=101,
        email="owner101@test.com",
        full_name="Fleet Owner 101",
        role=UserRole.COMPANY_ADMIN,
        company_id=10,
        is_active=True
    )


@pytest.fixture
def other_owner_user():
    return User(
        id=102,
        email="owner102@test.com",
        full_name="Fleet Owner 102",
        role=UserRole.COMPANY_ADMIN,
        company_id=99,
        is_active=True
    )


@pytest.mark.asyncio
async def test_tracking_endpoints_end_to_end(client, db_session, mock_owner_user):
    from main import app

    # 1. Setup Company, Vehicle, Driver, Trip, and GPS Points with dynamic IDs
    comp = Company(company_name="Fleet 10 Logistics", owner_name="Fleet Owner 101", mobile_number="+919876543210")
    db_session.add(comp)
    await db_session.flush()

    mock_owner_user.company_id = comp.id
    app.dependency_overrides[get_current_user] = lambda: mock_owner_user

    driver = Driver(
        name="Ramesh Sharma",
        phone_number="+919876543211",
        company_id=comp.id,
        status=DriverStatus.ACTIVE,
        duty_status=DutyStatus.ON_DUTY,
        last_known_lat=30.4061,
        last_known_lng=77.9693,
        last_location_at=datetime(2026, 9, 22, 18, 30, 0, tzinfo=timezone.utc),
    )
    db_session.add(driver)
    await db_session.flush()

    vehicle = Vehicle(
        registration_number="HR26DX1234",
        make="Tata",
        model="Signa",
        company_id=comp.id,
        assigned_driver_id=driver.id,
        status=VehicleStatus.ACTIVE
    )
    db_session.add(vehicle)
    await db_session.flush()

    trip = Trip(
        trip_id="TRP-TEST-001",
        driver_id=driver.id,
        vehicle_id=vehicle.id,
        company_id=comp.id,
        status=TripStatus.IN_PROGRESS,
        origin_location="Delhi Gateway",
        destination_location="Dehradun Hub",
        actual_start_time=datetime(2026, 9, 22, 18, 0, 0, tzinfo=timezone.utc),
        actual_end_time=None,
        route_distance_km=250.0,
    )
    db_session.add(trip)
    await db_session.flush()

    # Add 5 GPS points
    t0 = datetime(2026, 9, 22, 18, 5, 0, tzinfo=timezone.utc)
    for i in range(5):
        pt = DriverLocation(
            driver_id=driver.id,
            company_id=comp.id,
            latitude=30.4000 + i * 0.002,
            longitude=77.9600 + i * 0.002,
            speed=12.5 + i,  # m/s (~45-55 km/h)
            heading=45.0,
            accuracy=4.0,
            timestamp=t0 + timedelta(minutes=i * 2),
            source=LocationSource.PHONE_GPS,
            trip_id="TRP-TEST-001"
        )
        db_session.add(pt)

    await db_session.flush()

    # --- Test 1: List tracking drivers ---
    res_drivers = client.get("/api/v1/tracking/drivers")
    assert res_drivers.status_code == 200
    drivers_data = res_drivers.json()
    assert len(drivers_data) >= 1
    d_match = next((d for d in drivers_data if d["id"] == driver.id), None)
    assert d_match is not None
    assert d_match["name"] == "Ramesh Sharma"
    assert d_match["vehicle_registration"] == "HR26DX1234"
    assert d_match["total_trips"] == 1
    assert d_match["gps_point_count"] == 5

    res_live = client.get(f"/api/v1/tracking/driver/{driver.id}/live")
    assert res_live.status_code == 200
    assert res_live.json()["vehicle_id"] == vehicle.id
    assert res_live.json()["vehicle_registration"] == "HR26DX1234"
    assert res_live.json()["trip_id"] == "TRP-TEST-001"

    vehicle_2 = Vehicle(
        registration_number="HR26DX9999",
        make="Tata",
        model="Prima",
        company_id=comp.id,
        status=VehicleStatus.ACTIVE,
    )
    db_session.add(vehicle_2)
    await db_session.flush()

    ambiguous_trip = Trip(
        trip_id="TRP-TEST-AMBIGUOUS",
        driver_id=driver.id,
        vehicle_id=vehicle_2.id,
        company_id=comp.id,
        status=TripStatus.IN_PROGRESS,
        actual_start_time=datetime(2026, 9, 22, 18, 1, 0, tzinfo=timezone.utc),
    )
    db_session.add(ambiguous_trip)
    await db_session.commit()

    res_ambiguous_live = client.get(f"/api/v1/tracking/driver/{driver.id}/live")
    assert res_ambiguous_live.status_code == 200
    assert res_ambiguous_live.json()["vehicle_id"] is None
    assert res_ambiguous_live.json()["trip_id"] is None

    res_ambiguous_drivers = client.get("/api/v1/tracking/drivers")
    assert res_ambiguous_drivers.status_code == 200
    ambiguous_driver = next(
        d for d in res_ambiguous_drivers.json() if d["id"] == driver.id
    )
    assert ambiguous_driver["vehicle_id"] is None
    assert ambiguous_driver["vehicle_registration"] is None

    await db_session.delete(ambiguous_trip)
    await db_session.commit()

    # --- Test 2: List driver trips ---
    res_trips = client.get(f"/api/v1/tracking/driver/{driver.id}/trips")
    assert res_trips.status_code == 200
    trips_data = res_trips.json()
    assert len(trips_data) == 1
    assert trips_data[0]["trip_id"] == "TRP-TEST-001"
    assert trips_data[0]["vehicle_registration"] == "HR26DX1234"
    assert trips_data[0]["gps_point_count"] == 5
    assert trips_data[0]["has_gps_data"] is True

    # --- Test 3: Get paginated locations chronologically ---
    res_locs = client.get(f"/api/v1/tracking/driver/{driver.id}/locations?trip_id=TRP-TEST-001")
    assert res_locs.status_code == 200
    locs_data = res_locs.json()
    assert locs_data["total_points"] == 5
    assert len(locs_data["points"]) == 5
    # Verify chronological order
    p_times = [p["timestamp"] for p in locs_data["points"]]
    assert p_times == sorted(p_times)
    # Verify speed_kmh calculation
    assert locs_data["points"][0]["speed_kmh"] == round(12.5 * 3.6, 1)
    assert locs_data["bounds"] is not None

    # --- Test 4: Driver analytics ---
    res_analytics = client.get(f"/api/v1/tracking/driver/{driver.id}/analytics?trip_id=TRP-TEST-001")
    assert res_analytics.status_code == 200
    analytics_data = res_analytics.json()
    assert analytics_data["total_trips"] == 1
    assert analytics_data["total_points_analyzed"] == 5
    assert analytics_data["total_recorded_distance_km"] > 0
    assert analytics_data["average_speed_kmh"] > 0

    # --- Test 5: Route history by numeric ID ---
    res_route = client.get(f"/api/v1/tracking/trip/{trip.id}/route")
    assert res_route.status_code == 200
    route_data = res_route.json()
    assert len(route_data) == 5

    # --- Test 6: Route history by string trip_id ---
    res_route_str = client.get(f"/api/v1/tracking/trip/TRP-TEST-001/route")
    assert res_route_str.status_code == 200
    assert len(res_route_str.json()) == 5

    # --- Test 7: Verify Route Aliases (/v1/tracking/* and /api/tracking/*) ---
    res_v1 = client.get("/v1/tracking/drivers")
    assert res_v1.status_code == 200
    assert len(res_v1.json()) >= 1

    res_api_alias = client.get("/api/tracking/drivers")
    assert res_api_alias.status_code == 200

    res_v1_trips = client.get(f"/v1/tracking/driver/{driver.id}/trips")
    assert res_v1_trips.status_code == 200
    assert len(res_v1_trips.json()) == 1

    res_v1_locs = client.get(f"/v1/tracking/driver/{driver.id}/locations")
    assert res_v1_locs.status_code == 200
    assert res_v1_locs.json()["total_points"] == 5

    # --- Test 8: Driver with NO trips ---
    driver_empty = Driver(
        name="Sunil Kumar",
        phone_number="+919876543299",
        company_id=comp.id,
        status=DriverStatus.ACTIVE,
        duty_status=DutyStatus.OFF_DUTY
    )
    db_session.add(driver_empty)
    await db_session.flush()

    res_empty_trips = client.get(f"/v1/tracking/driver/{driver_empty.id}/trips")
    assert res_empty_trips.status_code == 200
    assert res_empty_trips.json() == []

    # --- Test 9: GPS Range with NO records (future date) ---
    res_future_locs = client.get(f"/v1/tracking/driver/{driver.id}/locations?start_time=2030-01-01T00:00:00Z&end_time=2030-01-02T00:00:00Z")
    assert res_future_locs.status_code == 200
    future_data = res_future_locs.json()
    assert future_data["total_points"] == 0
    assert future_data["points"] == []

    # --- Test 10: Tenant Isolation: user from another company must get 404 ---
    app.dependency_overrides[get_current_user] = lambda: User(
        id=999,
        email="other@test.com",
        role=UserRole.COMPANY_ADMIN,
        company_id=comp.id + 999,
        is_active=True
    )
    res_forbidden = client.get(f"/api/v1/tracking/driver/{driver.id}/locations")
    assert res_forbidden.status_code == 404

    res_forbidden_trips = client.get(f"/api/v1/tracking/driver/{driver.id}/trips")
    assert res_forbidden_trips.status_code == 404

    res_forbidden_v1 = client.get(f"/v1/tracking/driver/{driver.id}/locations")
    assert res_forbidden_v1.status_code == 404

    # --- Test 11: Missing/Invalid Authentication returns 401 ---
    app.dependency_overrides.pop(get_current_user, None)
    res_unauth = client.get("/v1/tracking/drivers")
    assert res_unauth.status_code == 401
