"""
Integration tests for the 4 Trip & Trip Intelligence Feature Upgrades:
1. Verification bundle (POD, Start Selfie, Inspections) & Scoped Consignee Tracking Link
2. Vehicle compliance expiry suitability checks & Fuel theft/idling root-cause attribution
3. Best Truck & Driver Recommender + Empty-Return / Backhaul analysis
4. Per-tenant CompanyIntelligenceConfig overrides
"""

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from models.company import Company
from models.company_intelligence_config import CompanyIntelligenceConfig
from models.driver_domain import Driver, DriverStatus
from models.fuel_domain import FuelTransaction, FuelTransactionType
from models.fuel_log import FuelLog
from models.location_tracking import LocationSource, VehicleCurrentLocation
from models.proof_of_delivery import ProofOfDelivery
from models.trip_domain import Trip, TripStatus
from models.trip_start_selfie import TripStartSelfie
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from models.vehicle_inspection import InspectionStatus, InspectionType, VehicleInspection
from routers.trip_domain import (
    create_or_get_tracking_link,
    get_trip_verification_bundle,
    public_track_trip,
    revoke_tracking_link,
)
from schemas.pre_trip_intelligence import (
    AssetRecommendRequest,
    PreTripEvaluateRequest,
    RecommendationDecision,
    SuitabilityStatus,
)
from schemas.trip_intelligence import InsightType
from services.dispatch_recommender_service import DispatchRecommenderService
from services.dispatch_suitability_service import DispatchSuitabilityService
from services.pre_trip_intelligence import PreTripIntelligenceService
from services.trip_intelligence_service import TripIntelligenceService
from tests.intelligence.test_fleet_intelligence_integrity import SessionUnitOfWork


@pytest.mark.asyncio
async def test_verification_bundle_and_public_tracking_share(db_session):
    now = datetime.now(timezone.utc)
    comp = Company(company_name=f"Verif-{uuid.uuid4().hex[:6]}", owner_name="Owner", mobile_number=f"m_{uuid.uuid4().hex[:8]}")
    db_session.add(comp)
    await db_session.flush()

    user = User(
        company_id=comp.id,
        full_name="Dispatcher",
        mobile_number=f"91{uuid.uuid4().hex[:8]}",
        password_hash="hash",
        role=UserRole.COMPANY_ADMIN,
        is_active=True,
    )
    v = Vehicle(company_id=comp.id, registration_number=f"MH-{uuid.uuid4().hex[:4].upper()}", status=VehicleStatus.ACTIVE)
    d = Driver(company_id=comp.id, name="Ramesh", phone_number=f"92{uuid.uuid4().hex[:8]}", status=DriverStatus.ACTIVE)
    db_session.add_all([user, v, d])
    await db_session.flush()

    trip = Trip(
        company_id=comp.id,
        vehicle_id=v.id,
        driver_id=d.id,
        trip_id=f"TRP-{uuid.uuid4().hex[:6].upper()}",
        status=TripStatus.IN_PROGRESS,
        origin_location="Mumbai",
        origin_lat=19.076,
        origin_lng=72.877,
        destination_location="Pune",
        destination_lat=18.520,
        destination_lng=73.856,
        route_distance_km=150.0,
        revenue=45000.0,
        receiver_name="Suresh Client",
        receiver_phone="+919999999999",
        receiver_city="Pune",
        actual_start_time=now - timedelta(hours=2),
    )
    db_session.add(trip)
    await db_session.flush()

    selfie = TripStartSelfie(
        trip_id=trip.id,
        driver_id=d.id,
        vehicle_id=v.id,
        company_id=comp.id,
        registration_number=v.registration_number,
        selfie_url="https://example.com/selfie.jpg",
        verification_status="VERIFIED",
    )
    insp = VehicleInspection(
        driver_id=d.id,
        vehicle_id=v.id,
        company_id=comp.id,
        inspection_type=InspectionType.PRE_TRIP,
        overall_status=InspectionStatus.PASS,
        items=[{"name": "Brakes", "passed": True}],
    )
    db_session.add_all([selfie, insp])
    await db_session.commit()

    # Before POD: not settlement-ready
    bundle_before = await get_trip_verification_bundle(trip.id, db=db_session, current_user=user)
    assert bundle_before["start_selfie"]["selfie_url"] == "https://example.com/selfie.jpg"
    assert len(bundle_before["inspections"]) == 1
    assert bundle_before["settlement_readiness"]["ready"] is False

    # Add POD
    pod = ProofOfDelivery(
        trip_id=trip.id,
        driver_id=d.id,
        company_id=comp.id,
        signature_url="https://example.com/sig.png",
        receiver_name="Suresh Client",
    )
    db_session.add(pod)
    await db_session.commit()

    bundle_after = await get_trip_verification_bundle(trip.id, db=db_session, current_user=user)
    assert bundle_after["settlement_readiness"]["ready"] is True
    assert bundle_after["pod"]["receiver_name"] == "Suresh Client"

    # Tracking link creation & public read (zero PII / revenue)
    link_res = await create_or_get_tracking_link(trip.id, db=db_session, current_user=user)
    assert link_res["token"]
    pub = await public_track_trip(link_res["token"], db=db_session)
    assert pub["trip_id"] == trip.trip_id
    assert pub["pod_submitted"] is True
    assert "revenue" not in pub
    assert "receiver_phone" not in pub

    # Revoke
    rev = await revoke_tracking_link(trip.id, db=db_session, current_user=user)
    assert rev["revoked"] is True
    with pytest.raises(Exception):
        await public_track_trip(link_res["token"], db=db_session)


@pytest.mark.asyncio
async def test_compliance_expiry_and_fuel_theft_idling_attribution(db_session):
    now = datetime.now(timezone.utc)
    today = date.today()
    comp = Company(company_name=f"Comp-{uuid.uuid4().hex[:6]}", owner_name="Owner", mobile_number=f"m_{uuid.uuid4().hex[:8]}")
    db_session.add(comp)
    await db_session.flush()

    v_expired = Vehicle(
        company_id=comp.id,
        registration_number=f"EXP-{uuid.uuid4().hex[:4].upper()}",
        status=VehicleStatus.ACTIVE,
        insurance_expiry=today - timedelta(days=5),
    )
    v_soon = Vehicle(
        company_id=comp.id,
        registration_number=f"SOON-{uuid.uuid4().hex[:4].upper()}",
        status=VehicleStatus.ACTIVE,
        permit_expiry=today + timedelta(days=3),
    )
    db_session.add_all([v_expired, v_soon])
    await db_session.flush()

    suit_svc = DispatchSuitabilityService(db_session)
    res_exp = await suit_svc.evaluate_dispatch_suitability(company_id=comp.id, vehicle_id=v_expired.id)
    assert res_exp.vehicle_suitability.status == SuitabilityStatus.UNSUITABLE
    assert any("insurance expired" in r.lower() for r in res_exp.vehicle_suitability.reasons)

    res_soon = await suit_svc.evaluate_dispatch_suitability(company_id=comp.id, vehicle_id=v_soon.id)
    assert res_soon.vehicle_suitability.status == SuitabilityStatus.MARGINAL
    assert any("permit expires soon" in r.lower() for r in res_soon.vehicle_suitability.reasons)

    # Post-trip Fuel Theft + Idling root causes
    t_start = now - timedelta(hours=8)
    trip = Trip(
        company_id=comp.id,
        vehicle_id=v_soon.id,
        trip_id=f"TRP-{uuid.uuid4().hex[:6].upper()}",
        status=TripStatus.COMPLETED,
        planned_distance=200.0,
        actual_distance=200.0,
        planned_fuel_liters=50.0,
        actual_fuel_liters=75.0,
        actual_start_time=t_start,
        actual_end_time=now,
    )
    db_session.add(trip)
    await db_session.flush()

    # Stationary idling for 2 hours + a sudden fuel theft drop of 18L
    logs = [
        FuelLog(vehicle_id=v_soon.id, timestamp=t_start + timedelta(hours=1), raw_level=120.0, filtered_level=120.0, speed=0.0),
        FuelLog(vehicle_id=v_soon.id, timestamp=t_start + timedelta(hours=2), raw_level=117.0, filtered_level=117.0, speed=0.0),
        FuelLog(vehicle_id=v_soon.id, timestamp=t_start + timedelta(hours=3), raw_level=114.5, filtered_level=114.5, speed=0.0),
        FuelLog(vehicle_id=v_soon.id, timestamp=t_start + timedelta(hours=4), raw_level=96.5, filtered_level=96.5, expected_level=114.0, speed=0.0, is_theft_alert=True),
    ]
    tx = FuelTransaction(
        vehicle_id=v_soon.id,
        company_id=comp.id,
        amount_liters=60.0,
        total_cost=5700.0,
        variance_liters=-8.5,
        timestamp=t_start + timedelta(hours=5),
        transaction_type=FuelTransactionType.FILL,
    )
    db_session.add_all(logs + [tx])
    await db_session.commit()

    svc = TripIntelligenceService(SessionUnitOfWork(db_session))
    intel = await svc.compute_intelligence(trip)
    types = {i.insight_type for i in intel.insights}
    assert InsightType.FUEL_THEFT in types
    assert InsightType.EXCESSIVE_IDLING in types


@pytest.mark.asyncio
async def test_recommender_empty_return_and_tenant_config(db_session):
    comp = Company(company_name=f"Rec-{uuid.uuid4().hex[:6]}", owner_name="Owner", mobile_number=f"m_{uuid.uuid4().hex[:8]}")
    db_session.add(comp)
    await db_session.flush()

    # Tenant custom config: high TAKE threshold (30%), custom fuel price 95
    cfg = CompanyIntelligenceConfig(
        company_id=comp.id,
        take_margin_pct=30.0,
        review_margin_pct=5.0,
        target_margin_pct=15.0,
        default_fuel_price_per_liter=95.0,
        enable_empty_return_analysis=True,
    )
    db_session.add(cfg)

    v_near = Vehicle(company_id=comp.id, registration_number="NEAR-01", status=VehicleStatus.ACTIVE, vehicle_class="HEAVY_DUTY")
    v_far = Vehicle(company_id=comp.id, registration_number="FAR-02", status=VehicleStatus.ACTIVE, vehicle_class="HEAVY_DUTY")
    d_best = Driver(company_id=comp.id, name="Ace Driver", phone_number=f"93{uuid.uuid4().hex[:8]}", status=DriverStatus.ACTIVE, driver_score=96.0)
    db_session.add_all([v_near, v_far, d_best])
    await db_session.flush()

    now = datetime.now(timezone.utc)
    db_session.add_all([
        VehicleCurrentLocation(
            vehicle_id=v_near.id,
            source=LocationSource.HARDWARE_GPS,
            latitude=19.08,
            longitude=72.88,
            speed=0.0,
            last_timestamp=now,
            last_received_at=now,
        ),
        VehicleCurrentLocation(
            vehicle_id=v_far.id,
            source=LocationSource.HARDWARE_GPS,
            latitude=28.61,
            longitude=77.20,
            speed=0.0,
            last_timestamp=now,
            last_received_at=now,
        ),
    ])
    await db_session.commit()

    rec_svc = DispatchRecommenderService(db_session)
    recs = await rec_svc.recommend_assets(
        AssetRecommendRequest(origin_lat=19.076, origin_lng=72.877, route_distance_km=300.0),
        company_id=comp.id,
    )
    assert recs.vehicles[0].registration_number == "NEAR-01"
    assert recs.drivers[0].driver_id == d_best.id

    # Pre-trip uses tenant's 95 INR/L, 30% TAKE threshold, and computes EMPTY_RETURN for >=150km
    pti = PreTripIntelligenceService(db_session)
    eval_res = await pti.evaluate_trip(
        PreTripEvaluateRequest(
            vehicle_id=v_near.id,
            origin_location="Mumbai",
            origin_lat=19.076,
            origin_lng=72.877,
            destination_location="Pune",
            destination_lat=18.520,
            destination_lng=73.856,
            route_distance_km=200.0,
            route_duration_hours=5.0,
            revenue=10000.0,  # ~22% margin -> REVIEW because tenant take_margin_pct=30% (would be TAKE under 15% default)
        ),
        company_id=comp.id,
    )
    assert eval_res.has_backhaul_scheduled is False
    assert eval_res.estimated_empty_return_cost is not None and eval_res.estimated_empty_return_cost > 0
    assert eval_res.round_trip_breakeven_freight > eval_res.expected_total_cost
    assert eval_res.recommendation == RecommendationDecision.REVIEW
    fuel_price_assump = next(a for a in eval_res.assumptions if a.metric == "Fuel Price")
    assert fuel_price_assump.value == 95.0
