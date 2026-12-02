"""
Tests for Trip Intelligence & Dispatch Algorithmic Upgrades:
- Snapshot/route baseline fallbacks in TripIntelligenceService
- Geospatial lane matching and distance-normalized historical comparisons
- Category-aware live cost projection & polyline-snapped remaining distance
- Company fuel price baseline & cargo load-adjusted mileage
- Schedule overlap & HOS rest gap detection in DispatchSuitabilityService
"""

import uuid
from datetime import datetime, timedelta, timezone

import polyline as polyline_codec
import pytest

from models.company import Company
from models.driver_domain import Driver, DriverStatus
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from models.fuel_domain import FuelTransaction, FuelTransactionType
from models.trip_domain import Trip, TripStatus
from models.vehicle_domain import Vehicle, VehicleStatus
from schemas.pre_trip_intelligence import PreTripEvaluateRequest, SuitabilityStatus
from services.dispatch_suitability_service import DispatchSuitabilityService
from services.live_trip_intelligence import LiveTripIntelligenceService
from services.pre_trip_intelligence import PreTripIntelligenceService
from services.trip_intelligence_service import TripIntelligenceService
from tests.intelligence.test_fleet_intelligence_integrity import SessionUnitOfWork


@pytest.mark.asyncio
async def test_pre_trip_company_fuel_price_and_toll_passthrough(db_session):
    comp = Company(
        company_name=f"FuelBase-{uuid.uuid4().hex[:6]}",
        owner_name="Owner",
        mobile_number=f"m_{uuid.uuid4().hex[:8]}",
    )
    db_session.add(comp)
    await db_session.flush()

    v = Vehicle(
        company_id=comp.id,
        registration_number=f"MH-{uuid.uuid4().hex[:4].upper()}",
        status=VehicleStatus.ACTIVE,
        vehicle_class="HEAVY_DUTY",
        payload_capacity_tonnes=20.0,
    )
    db_session.add(v)
    await db_session.flush()

    # Recent company fuel transaction at 92 INR/L
    tx = FuelTransaction(
        vehicle_id=v.id,
        company_id=comp.id,
        amount_liters=100.0,
        price_per_liter=92.0,
        total_cost=9200.0,
        timestamp=datetime.now(timezone.utc) - timedelta(days=2),
        transaction_type=FuelTransactionType.FILL,
    )
    db_session.add(tx)
    await db_session.flush()

    svc = PreTripIntelligenceService(db_session)
    req = PreTripEvaluateRequest(
        vehicle_id=v.id,
        origin_location="Mumbai",
        destination_location="Pune",
        route_distance_km=150.0,
        route_duration_hours=3.5,
        route_toll_estimate=420.0,
        cargo_weight=18.0,
        revenue=25000.0,
    )
    resp = await svc.evaluate_trip(req, company_id=comp.id)

    assert resp.expected_toll == 420.0
    assert "company_fuel_transactions" in resp.data_sources
    price_assump = next((a for a in resp.assumptions if a.metric == "Fuel Price"), None)
    assert price_assump is not None
    assert price_assump.value == 92.0


@pytest.mark.asyncio
async def test_schedule_overlap_and_hos_rest_gap(db_session):
    now = datetime.now(timezone.utc)
    comp = Company(
        company_name=f"Sched-{uuid.uuid4().hex[:6]}",
        owner_name="Owner",
        mobile_number=f"m_{uuid.uuid4().hex[:8]}",
    )
    db_session.add(comp)
    await db_session.flush()

    v = Vehicle(company_id=comp.id, registration_number=f"DL-{uuid.uuid4().hex[:4].upper()}", status=VehicleStatus.ACTIVE)
    d = Driver(company_id=comp.id, name="Test Driver", phone_number=f"99{uuid.uuid4().hex[:8]}", status=DriverStatus.ACTIVE)
    db_session.add_all([v, d])
    await db_session.flush()

    # Scheduled trip tomorrow 10:00 - 18:00
    sched = Trip(
        company_id=comp.id,
        vehicle_id=v.id,
        driver_id=d.id,
        trip_id=f"TRP-{uuid.uuid4().hex[:6].upper()}",
        status=TripStatus.CREATED,
        planned_start_time=now + timedelta(hours=20),
        planned_end_time=now + timedelta(hours=28),
    )
    # Recently completed trip 2h ago (insufficient HOS rest for >250km)
    recent = Trip(
        company_id=comp.id,
        vehicle_id=v.id,
        driver_id=d.id,
        trip_id=f"TRP-{uuid.uuid4().hex[:6].upper()}",
        status=TripStatus.COMPLETED,
        actual_start_time=now - timedelta(hours=12),
        actual_end_time=now - timedelta(hours=2),
    )
    db_session.add_all([sched, recent])
    await db_session.flush()

    suit_svc = DispatchSuitabilityService(db_session)
    # Overlapping window
    res_overlap = await suit_svc.evaluate_dispatch_suitability(
        company_id=comp.id,
        vehicle_id=v.id,
        driver_id=d.id,
        planned_start=now + timedelta(hours=22),
        planned_end=now + timedelta(hours=30),
        route_distance_km=400.0,
    )
    assert res_overlap.vehicle_suitability.status == SuitabilityStatus.MARGINAL
    assert any("overlapping" in r.lower() for r in res_overlap.vehicle_suitability.reasons)

    # Immediate dispatch within HOS cooldown
    res_hos = await suit_svc.evaluate_dispatch_suitability(
        company_id=comp.id,
        vehicle_id=v.id,
        driver_id=d.id,
        planned_start=now,
        planned_end=now + timedelta(hours=8),
        route_distance_km=400.0,
    )
    assert res_hos.driver_suitability.status == SuitabilityStatus.MARGINAL
    assert any("rest" in r.lower() for r in res_hos.driver_suitability.reasons)


@pytest.mark.asyncio
async def test_live_polyline_snap_and_upfront_fuel_projection(db_session):
    now = datetime.now(timezone.utc)
    coords = [(28.60, 77.00), (28.60, 77.50), (28.60, 78.00)]
    encoded = polyline_codec.encode(coords)

    rem_km = LiveTripIntelligenceService._remaining_route_distance_km(
        curr_lat=28.60,
        curr_lng=77.50,
        encoded_polyline=encoded,
        dest_lat=28.60,
        dest_lng=78.00,
    )
    assert rem_km is not None
    assert 40.0 < rem_km < 60.0

    # Upfront diesel fill of 6,000 against 10,000 expected_cost (6,000 expected_fuel_cost)
    # at 20% elapsed should NOT extrapolate 6,000 / 0.20 = 30,000!
    trip = Trip(
        id=9915,
        trip_id=f"TRIP-{uuid.uuid4().hex[:6]}",
        actual_start_time=now - timedelta(hours=2),
        expected_cost=10000.0,
        expected_profit=15000.0,
        expected_revenue=25000.0,
        intelligence_snapshot={
            "expected_total_cost": 10000.0,
            "expected_fuel_cost": 6000.0,
            "expected_profit": 15000.0,
            "expected_revenue": 25000.0,
            "expected_duration_hours": 10.0,
        },
    )
    fuel_exp = Expense(
        trip_id=trip.id,
        company_id=1,
        vehicle_id=1,
        business_id=f"EXP-{uuid.uuid4().hex[:6]}",
        origin_id=str(uuid.uuid4()),
        category=ExpenseCategory.FUEL,
        amount=6000.0,
        status=ExpenseStatus.APPROVED,
        expense_date=now,
    )
    db_session.add(fuel_exp)
    await db_session.flush()

    svc = LiveTripIntelligenceService(db_session)
    live = await svc.compute_live_health(trip)
    assert live.projected_total_cost <= 11000.0


@pytest.mark.asyncio
async def test_post_trip_snapshot_fallback_and_geospatial_corridor(db_session):
    now = datetime.now(timezone.utc)
    comp = Company(
        company_name=f"Post-{uuid.uuid4().hex[:6]}",
        owner_name="Owner",
        mobile_number=f"m_{uuid.uuid4().hex[:8]}",
    )
    db_session.add(comp)
    await db_session.flush()

    v = Vehicle(company_id=comp.id, registration_number=f"KA-{uuid.uuid4().hex[:4].upper()}", status=VehicleStatus.ACTIVE)
    db_session.add(v)
    await db_session.flush()

    # Historical trip with slightly different text string ("Bhiwandi, Mumbai") within 25km of current origin
    hist_trip = Trip(
        company_id=comp.id,
        vehicle_id=v.id,
        trip_id=f"TRP-{uuid.uuid4().hex[:6].upper()}",
        status=TripStatus.COMPLETED,
        origin_location="Bhiwandi, Mumbai",
        origin_lat=19.2813,
        origin_lng=73.0483,
        destination_location="Chakan, Pune",
        destination_lat=18.7606,
        destination_lng=73.8636,
        actual_distance=160.0,
        actual_fuel_liters=40.0,
        planned_cost=8000.0,
        actual_start_time=now - timedelta(days=5, hours=4),
        actual_end_time=now - timedelta(days=5),
    )
    # Current trip created without explicit planned_* fields (relying on route_* & intelligence_snapshot)
    curr_trip = Trip(
        company_id=comp.id,
        vehicle_id=v.id,
        trip_id=f"TRP-{uuid.uuid4().hex[:6].upper()}",
        status=TripStatus.COMPLETED,
        origin_location="Mumbai Hub",
        origin_lat=19.1500,
        origin_lng=72.9900,
        destination_location="Pune Yard",
        destination_lat=18.6200,
        destination_lng=73.8100,
        route_distance_km=150.0,
        route_duration_hours=4.0,
        actual_distance=155.0,
        actual_fuel_liters=38.0,
        revenue=20000.0,
        expected_cost=7500.0,
        expected_profit=12500.0,
        expected_revenue=20000.0,
        intelligence_snapshot={
            "expected_distance": 150.0,
            "expected_duration_hours": 4.0,
            "expected_fuel_liters": 37.5,
            "expected_total_cost": 7500.0,
        },
        actual_start_time=now - timedelta(hours=4),
        actual_end_time=now,
    )
    db_session.add_all([hist_trip, curr_trip])
    await db_session.flush()

    exp = Expense(
        company_id=comp.id,
        trip_id=curr_trip.id,
        vehicle_id=v.id,
        business_id=f"EXP-{uuid.uuid4().hex[:6]}",
        origin_id=str(uuid.uuid4()),
        category=ExpenseCategory.FUEL,
        amount=7200.0,
        status=ExpenseStatus.APPROVED,
        expense_date=now,
    )
    db_session.add(exp)
    await db_session.commit()

    uow = SessionUnitOfWork(db_session)
    svc = TripIntelligenceService(uow)
    res = await svc.compute_intelligence(curr_trip)

    # Planned baselines populated from snapshot/route
    dist_pva = next(p for p in res.planned_vs_actual if p.metric == "distance")
    assert dist_pva.has_data is True
    assert dist_pva.planned == 150.0

    # Distance-normalized & geospatial lane comparisons active
    metrics = {c.metric for c in res.historical_comparisons}
    assert "cost_per_km_vs_vehicle" in metrics
    assert "mileage_vs_vehicle" in metrics
    assert "cost_vs_route" in metrics
    assert res.efficiency_score.has_sufficient_data is True
