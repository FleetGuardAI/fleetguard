"""
Unit tests for Maintenance & Trip batch OES CitationPointer lookups in FleetIntelligenceEngine.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from infrastructure.uow import RepositoryRegistry
from models.company import Company, CompanyStatus
from models.maintenance_domain import (
    MaintenanceCategory,
    MaintenanceRecord,
    MaintenanceStatus,
)
from models.operational_event import (
    CaptureMethod,
    EntityType,
    EventType,
    OperationalEvent,
    VerificationStatus as OESVerificationStatus,
)
from models.trip_domain import Trip, TripStatus
from models.vehicle_domain import Vehicle, VehicleStatus
from services.fleet_intelligence_engine import FleetIntelligenceEngine


class _TestUoW:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repositories = RepositoryRegistry(session)


async def _create_company_and_vehicles(db_session: AsyncSession):
    uid = uuid.uuid4().hex[:6]
    digits = f"{uuid.uuid4().int % 100000:05d}"
    comp = Company(
        company_name=f"MaintTrip Co {uid}",
        owner_name="Owner",
        mobile_number=f"+91984{digits}11",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()

    v1 = Vehicle(
        registration_number=f"MH12MT{uid[:4].upper()}1",
        make="Tata",
        model="Signa",
        status=VehicleStatus.ACTIVE,
        company_id=comp.id,
        current_odometer=52000.0,
        last_service_odometer=40000.0,
        maintenance_interval_km=10000.0,  # Overdue by 2000 km
    )
    v2 = Vehicle(
        registration_number=f"MH12MT{uid[:4].upper()}2",
        make="Ashok Leyland",
        model="2820",
        status=VehicleStatus.ACTIVE,
        company_id=comp.id,
        current_odometer=29700.0,
        last_service_odometer=20000.0,
        maintenance_interval_km=10000.0,  # Due soon within 300 km
    )
    db_session.add_all([v1, v2])
    await db_session.flush()
    return comp.id, v1, v2, uid, datetime.now(timezone.utc)


@pytest.mark.asyncio
async def test_maintenance_priorities_populates_tier1_tier2_citations_capped_at_5(
    db_session: AsyncSession, monkeypatch
):
    """get_maintenance_priorities resolves Tier-1 UUID and Tier-2 entity fallbacks in <=2 OES queries (max 5)."""
    cid, v1, v2, uid, now = await _create_company_and_vehicles(db_session)

    # Create 7 maintenance records on v1 (> 5 cap) to trigger repeat + overdue findings:
    # - 1 with Tier-1 verified_event UUID
    # - 1 with Tier-2 EntityType.MAINTENANCE fallback by business_id (older + newer event -> newest wins)
    # - 5 with Tier-2 fallback by str(rec.id)
    tier1_ev = OperationalEvent(
        id=uuid.uuid4(),
        company_id=cid,
        event_type=EventType.MAINTENANCE_COMPLETED,
        entity_type=EntityType.MAINTENANCE,
        entity_id=f"MNT-T1-{uid}",
        occurred_at=now - timedelta(hours=4),
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=OESVerificationStatus.VERIFIED,
        payload={"cost": 9500},
    )
    tier2_older_ev = OperationalEvent(
        id=uuid.uuid4(),
        company_id=cid,
        event_type=EventType.MAINTENANCE_CREATED,
        entity_type=EntityType.MAINTENANCE,
        entity_id=f"MNT-T2-BIZ-{uid}",
        occurred_at=now - timedelta(days=5),
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=OESVerificationStatus.PENDING,
        payload={},
    )
    tier2_latest_ev = OperationalEvent(
        id=uuid.uuid4(),
        company_id=cid,
        event_type=EventType.MAINTENANCE_COMPLETED,
        entity_type=EntityType.MAINTENANCE,
        entity_id=f"MNT-T2-BIZ-{uid}",
        occurred_at=now - timedelta(hours=8),
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=OESVerificationStatus.VERIFIED,
        payload={},
    )
    v2_ev = OperationalEvent(
        id=uuid.uuid4(),
        company_id=cid,
        event_type=EventType.MAINTENANCE_SCHEDULED,
        entity_type=EntityType.MAINTENANCE,
        entity_id=f"MNT-V2-{uid}",
        occurred_at=now - timedelta(hours=2),
        capture_method=CaptureMethod.SYSTEM_GENERATED,
        verification_status=OESVerificationStatus.VERIFIED,
        payload={},
    )
    db_session.add_all([tier1_ev, tier2_older_ev, tier2_latest_ev, v2_ev])
    await db_session.flush()

    rec_t1 = MaintenanceRecord(
        business_id=f"MNT-T1-{uid}",
        company_id=cid,
        vehicle_id=v1.id,
        category=MaintenanceCategory.REPAIR,
        status=MaintenanceStatus.COMPLETED,
        service_type="Engine Overhaul",
        cost=9500.0,
        scheduled_date=now - timedelta(days=1),
        completed_date=now - timedelta(days=1),
        origin_type="verified_event",
        origin_id=str(tier1_ev.id),
    )
    rec_t2_biz = MaintenanceRecord(
        business_id=f"MNT-T2-BIZ-{uid}",
        company_id=cid,
        vehicle_id=v1.id,
        category=MaintenanceCategory.BRAKE_INSPECTION if hasattr(MaintenanceCategory, "BRAKE_INSPECTION") else MaintenanceCategory.INSPECTION,
        status=MaintenanceStatus.COMPLETED,
        service_type="Brake Service",
        cost=4200.0,
        scheduled_date=now - timedelta(days=2),
        completed_date=now - timedelta(days=2),
        origin_type="manual_entry",
        origin_id="user_1",
    )
    rec_v2 = MaintenanceRecord(
        business_id=f"MNT-V2-{uid}",
        company_id=cid,
        vehicle_id=v2.id,
        category=MaintenanceCategory.PREVENTIVE,
        status=MaintenanceStatus.SCHEDULED,
        service_type=None,  # Tests fallback to rec.business_id in label
        cost=1500.0,
        scheduled_date=now - timedelta(days=3),
        origin_type="verified_event",
        origin_id="manual_entry",  # malformed non-UUID -> safely ignored in Tier 1, resolves via Tier 2
    )
    db_session.add_all([rec_t1, rec_t2_biz, rec_v2])
    await db_session.flush()

    extra_recs = []
    for idx in range(5):
        r = MaintenanceRecord(
            business_id=f"MNT-EXTRA-{uid}-{idx}",
            company_id=cid,
            vehicle_id=v1.id,
            category=MaintenanceCategory.OIL_CHANGE,
            status=MaintenanceStatus.COMPLETED,
            service_type=f"Oil Service {idx}",
            cost=1200.0 + idx,
            scheduled_date=now - timedelta(days=10 + idx),
            completed_date=now - timedelta(days=10 + idx),
        )
        db_session.add(r)
        extra_recs.append(r)
    await db_session.flush()

    for idx, r in enumerate(extra_recs):
        db_session.add(
            OperationalEvent(
                id=uuid.uuid4(),
                company_id=cid,
                event_type=EventType.MAINTENANCE_COMPLETED,
                entity_type=EntityType.MAINTENANCE,
                entity_id=str(r.id),
                occurred_at=now - timedelta(days=10 + idx),
                capture_method=CaptureMethod.MANUAL_ENTRY,
                verification_status=OESVerificationStatus.VERIFIED,
                payload={},
            )
        )
    await db_session.flush()

    oes_query_count = 0
    orig_execute = db_session.execute

    async def spy_execute(statement, *args, **kwargs):
        nonlocal oes_query_count
        if "operational_events" in str(statement):
            oes_query_count += 1
        return await orig_execute(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "execute", spy_execute)

    engine = FleetIntelligenceEngine(_TestUoW(db_session), company_id=cid)
    resp = await engine.get_maintenance_priorities(limit=15)

    assert oes_query_count <= 2

    overdue_f = next(f for f in resp.findings if f.finding_id == f"FIND-MAINT-OVERDUE-{v1.id}")
    assert len(overdue_f.citations) == 5
    assert overdue_f.citations[0].event_id == str(tier1_ev.id)
    assert overdue_f.citations[0].label == "Maint · Engine Overhaul"
    assert overdue_f.citations[1].event_id == str(tier2_latest_ev.id)
    assert overdue_f.citations[1].label == "Maint · Brake Service"
    assert str(tier2_older_ev.id) not in {c.event_id for c in overdue_f.citations}
    assert overdue_f.supporting_timestamps == [c.occurred_at.isoformat() for c in overdue_f.citations]

    repeat_f = next(f for f in resp.findings if f.finding_id == f"FIND-MAINT-REPEAT-{v1.id}")
    assert len(repeat_f.citations) == 5
    assert repeat_f.evidence_records

    due_soon_f = next(f for f in resp.findings if f.finding_id == f"FIND-MAINT-DUE-SOON-{v2.id}")
    assert len(due_soon_f.citations) == 1
    assert due_soon_f.citations[0].event_id == str(v2_ev.id)
    assert due_soon_f.citations[0].label == f"Maint · MNT-V2-{uid}"


@pytest.mark.asyncio
async def test_analyze_trip_performance_populates_tier1_tier2_citations(
    db_session: AsyncSession, monkeypatch
):
    """analyze_trip_performance resolves Tier-1 UUID and Tier-2 EntityType.TRIP fallbacks in <=2 OES queries."""
    cid, v1, v2, uid, now = await _create_company_and_vehicles(db_session)

    trip_delay_ev = OperationalEvent(
        id=uuid.uuid4(),
        company_id=cid,
        event_type=EventType.TRIP_CREATED,
        entity_type=EntityType.TRIP,
        entity_id=f"TRP-DEL-{uid}",
        occurred_at=now - timedelta(hours=6),
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=OESVerificationStatus.VERIFIED,
        payload={},
    )
    trip_dist_older_ev = OperationalEvent(
        id=uuid.uuid4(),
        company_id=cid,
        event_type=EventType.TRIP_STARTED,
        entity_type=EntityType.TRIP,
        entity_id=f"TRP-DIST-{uid}",
        occurred_at=now - timedelta(days=2),
        capture_method=CaptureMethod.SYSTEM_GENERATED,
        verification_status=OESVerificationStatus.PENDING,
        payload={},
    )
    trip_dist_latest_ev = OperationalEvent(
        id=uuid.uuid4(),
        company_id=cid,
        event_type=EventType.TRIP_COMPLETED,
        entity_type=EntityType.TRIP,
        entity_id=f"TRP-DIST-{uid}",
        occurred_at=now - timedelta(hours=1),
        capture_method=CaptureMethod.TELEMATICS,
        verification_status=OESVerificationStatus.VERIFIED,
        payload={},
    )
    db_session.add_all([trip_delay_ev, trip_dist_older_ev, trip_dist_latest_ev])
    await db_session.flush()

    t_delayed = Trip(
        trip_id=f"TRP-DEL-{uid}",
        company_id=cid,
        vehicle_id=v1.id,
        status=TripStatus.CREATED,
        origin_location="Pune",
        destination_location="Mumbai",
        planned_start_time=now - timedelta(hours=5),
        origin_type="verified_event",
        origin_id=str(trip_delay_ev.id),
    )
    t_dist = Trip(
        trip_id=f"TRP-DIST-{uid}",
        company_id=cid,
        vehicle_id=v2.id,
        status=TripStatus.COMPLETED,
        origin_location="Delhi",
        destination_location="Jaipur",
        planned_distance=250.0,
        actual_distance=350.0,  # +40% distance deviation
        planned_start_time=now - timedelta(days=1),
        actual_end_time=now - timedelta(hours=1),
        origin_type="verified_event",
        origin_id="manual_entry",  # malformed UUID ignored without ValueError
    )
    t_unclosed = Trip(
        trip_id=f"TRP-UNC-{uid}",
        company_id=cid,
        vehicle_id=v1.id,
        status=TripStatus.IN_PROGRESS,
        origin_location="Chennai",
        destination_location="Bengaluru",
        actual_start_time=now - timedelta(hours=60),
        planned_start_time=now - timedelta(hours=61),
    )
    db_session.add_all([t_delayed, t_dist, t_unclosed])
    await db_session.flush()

    unclosed_ev = OperationalEvent(
        id=uuid.uuid4(),
        company_id=cid,
        event_type=EventType.TRIP_STARTED,
        entity_type=EntityType.TRIP,
        entity_id=str(t_unclosed.id),
        occurred_at=now - timedelta(hours=60),
        capture_method=CaptureMethod.WHATSAPP_BOT,
        verification_status=OESVerificationStatus.PENDING,
        payload={},
    )
    db_session.add(unclosed_ev)
    await db_session.flush()

    oes_query_count = 0
    orig_execute = db_session.execute

    async def spy_execute(statement, *args, **kwargs):
        nonlocal oes_query_count
        if "operational_events" in str(statement):
            oes_query_count += 1
        return await orig_execute(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "execute", spy_execute)

    engine = FleetIntelligenceEngine(_TestUoW(db_session), company_id=cid)
    analysis = await engine.analyze_trip_performance(days=30, limit=15)

    assert oes_query_count <= 2

    dep_f = next(f for f in analysis.findings if f.finding_id == f"FIND-TRIP-DEP-DELAY-{t_delayed.id}")
    assert len(dep_f.citations) == 1
    assert dep_f.citations[0].event_id == str(trip_delay_ev.id)
    assert dep_f.citations[0].label == f"Trip · TRP-DEL-{uid}"
    assert dep_f.supporting_timestamps == [c.occurred_at.isoformat() for c in dep_f.citations]
    assert dep_f.citations[0].occurred_at.replace(tzinfo=None) == trip_delay_ev.occurred_at.replace(tzinfo=None)

    dist_f = next(f for f in analysis.findings if f.finding_id == f"FIND-TRIP-DIST-DEV-{t_dist.id}")
    assert len(dist_f.citations) == 1
    assert dist_f.citations[0].event_id == str(trip_dist_latest_ev.id)
    assert dist_f.citations[0].label == f"Trip · TRP-DIST-{uid}"

    unc_f = next(f for f in analysis.findings if f.finding_id == f"FIND-TRIP-UNCLOSED-{t_unclosed.id}")
    assert len(unc_f.citations) == 1
    assert unc_f.citations[0].event_id == str(unclosed_ev.id)
    assert unc_f.citations[0].verification_status == "PENDING"


@pytest.mark.asyncio
async def test_maintenance_and_trip_citations_enforce_strict_tenant_isolation(
    db_session: AsyncSession,
):
    """Cross-tenant OperationalEvents are never cited via Tier-1 UUID or Tier-2 entity_id fallback."""
    cid, v1, _, uid, now = await _create_company_and_vehicles(db_session)

    other_digits = f"{uuid.uuid4().int % 100000:05d}"
    other_company = Company(
        company_name=f"Foreign Co {uid}",
        owner_name="Other",
        mobile_number=f"+91985{other_digits}22",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(other_company)
    await db_session.flush()

    foreign_maint_t1 = OperationalEvent(
        id=uuid.uuid4(),
        company_id=other_company.id,
        event_type=EventType.MAINTENANCE_COMPLETED,
        entity_type=EntityType.MAINTENANCE,
        entity_id=f"MNT-XT-{uid}",
        occurred_at=now - timedelta(hours=2),
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=OESVerificationStatus.VERIFIED,
        payload={},
    )
    foreign_trip_t2 = OperationalEvent(
        id=uuid.uuid4(),
        company_id=other_company.id,
        event_type=EventType.TRIP_CREATED,
        entity_type=EntityType.TRIP,
        entity_id=f"TRP-XT-{uid}",
        occurred_at=now - timedelta(hours=3),
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=OESVerificationStatus.VERIFIED,
        payload={},
    )
    db_session.add_all([foreign_maint_t1, foreign_trip_t2])
    await db_session.flush()

    db_session.add(
        MaintenanceRecord(
            business_id=f"MNT-XT-{uid}",
            company_id=cid,
            vehicle_id=v1.id,
            category=MaintenanceCategory.REPAIR,
            status=MaintenanceStatus.COMPLETED,
            service_type="Foreign Ref Repair",
            cost=5000.0,
            scheduled_date=now - timedelta(days=1),
            origin_type="verified_event",
            origin_id=str(foreign_maint_t1.id),
        )
    )
    db_session.add(
        Trip(
            trip_id=f"TRP-XT-{uid}",
            company_id=cid,
            vehicle_id=v1.id,
            status=TripStatus.CREATED,
            origin_location="A",
            destination_location="B",
            planned_start_time=now - timedelta(hours=4),
        )
    )
    await db_session.flush()

    engine = FleetIntelligenceEngine(_TestUoW(db_session), company_id=cid)
    maint_resp = await engine.get_maintenance_priorities(limit=10)
    trip_resp = await engine.analyze_trip_performance(days=30, limit=10)

    for f in maint_resp.findings + trip_resp.findings:
        assert f.citations == []
        assert f.supporting_timestamps == []
