"""
Unit tests for Pass 2 fuel citation pipeline in FleetIntelligenceEngine.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from infrastructure.uow import RepositoryRegistry
from models.company import Company, CompanyStatus
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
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


async def _seed_fleet_with_anomalies(db_session: AsyncSession, company_id_hint: int | None = None):
    uid = uuid.uuid4().hex[:6]
    comp = Company(
        company_name=f"Citation Co {uid}",
        owner_name="Owner",
        mobile_number=f"+9198{uid[:6]}11",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(comp)
    await db_session.flush()
    cid = comp.id

    v_good = Vehicle(
        registration_number=f"MH12GOOD{uid[:3].upper()}",
        make="Tata",
        model="Prima",
        status=VehicleStatus.ACTIVE,
        company_id=cid,
    )
    v_heavy = Vehicle(
        registration_number=f"MH12HVY{uid[:4].upper()}",
        make="BharatBenz",
        model="2823R",
        status=VehicleStatus.ACTIVE,
        company_id=cid,
    )
    db_session.add_all([v_good, v_heavy])
    await db_session.flush()

    now = datetime.now(timezone.utc)
    # v_good: 2 trips of 500km / 125L => 25 L/100km
    # v_heavy: 2 trips of 400km / 160L => 40 L/100km (triggers FIND-FUEL-HIGH-CONSUMPTION)
    trips = [
        Trip(
            trip_id=f"TRP-{uid}-1",
            company_id=cid,
            vehicle_id=v_good.id,
            status=TripStatus.COMPLETED,
            actual_distance=500.0,
            actual_fuel_liters=125.0,
            actual_end_time=now - timedelta(days=5),
        ),
        Trip(
            trip_id=f"TRP-{uid}-2",
            company_id=cid,
            vehicle_id=v_good.id,
            status=TripStatus.COMPLETED,
            actual_distance=500.0,
            actual_fuel_liters=125.0,
            actual_end_time=now - timedelta(days=3),
        ),
        Trip(
            trip_id=f"TRP-{uid}-3",
            company_id=cid,
            vehicle_id=v_heavy.id,
            status=TripStatus.COMPLETED,
            actual_distance=400.0,
            actual_fuel_liters=160.0,
            actual_end_time=now - timedelta(days=4),
        ),
        Trip(
            trip_id=f"TRP-{uid}-4",
            company_id=cid,
            vehicle_id=v_heavy.id,
            status=TripStatus.COMPLETED,
            actual_distance=400.0,
            actual_fuel_liters=160.0,
            actual_end_time=now - timedelta(days=2),
        ),
    ]
    db_session.add_all(trips)

    # Prior period fuel expense so spend surge triggers FIND-FUEL-SPEND-SURGE
    prev_exp = Expense(
        business_id=f"EXP-PREV-{uid}",
        company_id=cid,
        vehicle_id=v_good.id,
        category=ExpenseCategory.FUEL,
        amount=5000.0,
        status=ExpenseStatus.APPROVED,
        expense_date=now - timedelta(days=45),
        origin_type="manual_fuel_entry",
        origin_id="1",
    )
    db_session.add(prev_exp)
    await db_session.flush()
    return cid, v_good, v_heavy, now


@pytest.mark.asyncio
async def test_analyze_fuel_efficiency_populates_citations_in_single_batch_query(
    db_session: AsyncSession, monkeypatch
):
    """analyze_fuel_efficiency() populates up to 5 citations and supporting_timestamps with 1 OES batch query."""
    cid, v_good, v_heavy, now = await _seed_fleet_with_anomalies(db_session)

    # Create 7 approved fuel expenses with linked OperationalEvents on v_heavy (more than max 5 cap)
    # plus 1 on v_good with higher amount to test fleet-wide vs vehicle-scoped matching.
    heavy_events = []
    for i in range(7):
        ev = OperationalEvent(
            id=uuid.uuid4(),
            company_id=cid,
            event_type=EventType.FUEL_FILLED,
            entity_type=EntityType.VEHICLE,
            entity_id=str(v_heavy.id),
            occurred_at=now - timedelta(days=i + 1, hours=2),
            capture_method=CaptureMethod.MANUAL_ENTRY,
            verification_status=OESVerificationStatus.VERIFIED,
            payload={"liters": 50 + i},
        )
        db_session.add(ev)
        heavy_events.append((ev, 2000.0 + i * 500.0))

    good_ev = OperationalEvent(
        id=uuid.uuid4(),
        company_id=cid,
        event_type=EventType.FUEL_FILLED,
        entity_type=EntityType.VEHICLE,
        entity_id=str(v_good.id),
        occurred_at=now - timedelta(hours=12),
        capture_method=CaptureMethod.TELEMATICS,
        verification_status=OESVerificationStatus.PENDING,
        payload={"liters": 100.0},
    )
    db_session.add(good_ev)
    await db_session.flush()

    for idx, (ev, amt) in enumerate(heavy_events):
        db_session.add(
            Expense(
                business_id=f"EXP-HVY-{cid}-{idx}",
                company_id=cid,
                vehicle_id=v_heavy.id,
                category=ExpenseCategory.FUEL,
                amount=amt,
                status=ExpenseStatus.APPROVED,
                expense_date=now - timedelta(days=idx + 1),
                origin_type="manual_fuel_entry",
                origin_id="1",
                operational_event_id=ev.id,
            )
        )
    db_session.add(
        Expense(
            business_id=f"EXP-GOOD-{cid}",
            company_id=cid,
            vehicle_id=v_good.id,
            category=ExpenseCategory.FUEL,
            amount=12000.0,
            status=ExpenseStatus.APPROVED,
            expense_date=now - timedelta(hours=12),
            origin_type="manual_fuel_entry",
            origin_id="1",
            operational_event_id=good_ev.id,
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
    analysis = await engine.analyze_fuel_efficiency(period_days=30, compare_previous=True)

    assert oes_query_count == 1

    surge = next(f for f in analysis.findings if f.finding_id == "FIND-FUEL-SPEND-SURGE")
    assert len(surge.citations) == 5
    assert surge.citations[0].event_id == str(good_ev.id)
    assert surge.citations[0].event_type == "FUEL_FILLED"
    assert surge.citations[0].verification_status == "PENDING"
    assert surge.citations[0].label == "Fuel · ₹12,000"
    assert surge.supporting_timestamps == [c.occurred_at.isoformat() for c in surge.citations]

    heavy_finding = next(
        f for f in analysis.findings if f.finding_id == f"FIND-FUEL-HIGH-CONSUMPTION-{v_heavy.id}"
    )
    assert len(heavy_finding.citations) == 5
    heavy_ev_ids = {str(ev.id) for ev, _ in heavy_events}
    assert all(c.event_id in heavy_ev_ids for c in heavy_finding.citations)
    assert str(good_ev.id) not in {c.event_id for c in heavy_finding.citations}
    assert heavy_finding.citations[0].label == "Fuel · ₹5,000"
    assert heavy_finding.supporting_timestamps == [
        c.occurred_at.isoformat() for c in heavy_finding.citations
    ]
    assert heavy_finding.evidence_records  # fallback evidence_records preserved


@pytest.mark.asyncio
async def test_legacy_verified_event_fallback_and_malformed_origin_id_ignored(
    db_session: AsyncSession,
):
    """Legacy origin_type='verified_event' UUID resolves, while malformed origin_id like 'user_1' is ignored safely."""
    cid, v_good, v_heavy, now = await _seed_fleet_with_anomalies(db_session)

    legacy_ev = OperationalEvent(
        id=uuid.uuid4(),
        company_id=cid,
        event_type=EventType.FUEL_FILLED,
        entity_type=EntityType.VEHICLE,
        entity_id=str(v_heavy.id),
        occurred_at=now - timedelta(days=1),
        capture_method=CaptureMethod.TELEMATICS,
        verification_status=OESVerificationStatus.DISPUTED,
        payload={"liters": 75.0},
    )
    db_session.add(legacy_ev)
    await db_session.flush()

    exp_valid_legacy = Expense(
        business_id=f"EXP-LEG-OK-{cid}",
        company_id=cid,
        vehicle_id=v_heavy.id,
        category=ExpenseCategory.FUEL,
        amount=6000.0,
        status=ExpenseStatus.APPROVED,
        expense_date=now - timedelta(days=1),
        origin_type="verified_event",
        origin_id=str(legacy_ev.id),
        operational_event_id=None,
    )
    exp_malformed_verified = Expense(
        business_id=f"EXP-LEG-BAD-{cid}",
        company_id=cid,
        vehicle_id=v_heavy.id,
        category=ExpenseCategory.FUEL,
        amount=4000.0,
        status=ExpenseStatus.APPROVED,
        expense_date=now - timedelta(days=2),
        origin_type="verified_event",
        origin_id="user_1",
        operational_event_id=None,
    )
    exp_unlinked_rest = Expense(
        business_id=f"EXP-REST-{cid}",
        company_id=cid,
        vehicle_id=v_good.id,
        category=ExpenseCategory.FUEL,
        amount=3000.0,
        status=ExpenseStatus.APPROVED,
        expense_date=now - timedelta(days=3),
        origin_type="driver_app",
        origin_id="user_1",
        operational_event_id=None,
    )
    db_session.add_all([exp_valid_legacy, exp_malformed_verified, exp_unlinked_rest])
    await db_session.flush()

    engine = FleetIntelligenceEngine(_TestUoW(db_session), company_id=cid)
    analysis = await engine.analyze_fuel_efficiency(period_days=30, compare_previous=True)

    surge = next(f for f in analysis.findings if f.finding_id == "FIND-FUEL-SPEND-SURGE")
    assert len(surge.citations) == 1
    assert surge.citations[0].event_id == str(legacy_ev.id)
    assert surge.citations[0].verification_status == "DISPUTED"
    assert surge.citations[0].label == "Fuel · ₹6,000"


@pytest.mark.asyncio
async def test_cross_tenant_operational_event_never_cited(db_session: AsyncSession):
    """Cross-tenant OperationalEvent UUIDs are filtered out even if an expense row references them."""
    cid, _, v_heavy, now = await _seed_fleet_with_anomalies(db_session)

    other_uid = uuid.uuid4().hex[:6]
    other_company = Company(
        company_name=f"Other Co {other_uid}",
        owner_name="Other",
        mobile_number=f"+9197{other_uid[:6]}22",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(other_company)
    await db_session.flush()

    foreign_ev = OperationalEvent(
        id=uuid.uuid4(),
        company_id=other_company.id,
        event_type=EventType.FUEL_FILLED,
        entity_type=EntityType.VEHICLE,
        entity_id=str(v_heavy.id),
        occurred_at=now - timedelta(hours=6),
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=OESVerificationStatus.VERIFIED,
        payload={"liters": 90.0},
    )
    db_session.add(foreign_ev)
    await db_session.flush()

    db_session.add(
        Expense(
            business_id=f"EXP-XTENANT-{cid}",
            company_id=cid,
            vehicle_id=v_heavy.id,
            category=ExpenseCategory.FUEL,
            amount=8500.0,
            status=ExpenseStatus.APPROVED,
            expense_date=now - timedelta(hours=6),
            origin_type="verified_event",
            origin_id=str(foreign_ev.id),
            operational_event_id=foreign_ev.id,
        )
    )
    await db_session.flush()

    engine = FleetIntelligenceEngine(_TestUoW(db_session), company_id=cid)
    analysis = await engine.analyze_fuel_efficiency(period_days=30, compare_previous=True)

    for finding in analysis.findings:
        assert finding.citations == []
        assert str(foreign_ev.id) not in {c.event_id for c in finding.citations}


@pytest.mark.asyncio
async def test_get_fleet_anomalies_surfaces_fuel_citations(db_session: AsyncSession):
    """get_fleet_anomalies() preserves CitationPointers on fuel anomaly findings."""
    cid, _, v_heavy, now = await _seed_fleet_with_anomalies(db_session)

    ev = OperationalEvent(
        id=uuid.uuid4(),
        company_id=cid,
        event_type=EventType.FUEL_FILLED,
        entity_type=EntityType.VEHICLE,
        entity_id=str(v_heavy.id),
        occurred_at=now - timedelta(days=1),
        capture_method=CaptureMethod.MANUAL_ENTRY,
        verification_status=OESVerificationStatus.VERIFIED,
        payload={"liters": 70.0},
    )
    db_session.add(ev)
    await db_session.flush()

    db_session.add(
        Expense(
            business_id=f"EXP-ANOM-{cid}",
            company_id=cid,
            vehicle_id=v_heavy.id,
            category=ExpenseCategory.FUEL,
            amount=7500.0,
            status=ExpenseStatus.APPROVED,
            expense_date=now - timedelta(days=1),
            origin_type="manual_fuel_entry",
            origin_id="1",
            operational_event_id=ev.id,
        )
    )
    await db_session.flush()

    engine = FleetIntelligenceEngine(_TestUoW(db_session), company_id=cid)
    anomalies_resp = await engine.get_fleet_anomalies(category="FUEL_EFFICIENCY", limit=10)

    assert anomalies_resp.total_anomalies >= 2
    for finding in anomalies_resp.anomalies:
        assert len(finding.citations) == 1
        assert finding.citations[0].event_id == str(ev.id)
        assert finding.citations[0].label == "Fuel · ₹7,500"
        assert finding.supporting_timestamps == [finding.citations[0].occurred_at.isoformat()]
        assert finding.citations[0].occurred_at.replace(tzinfo=None) == ev.occurred_at.replace(tzinfo=None)
