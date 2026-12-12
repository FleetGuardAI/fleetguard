"""
FleetGuard — Dispatch Asset Recommender Service
Ranks eligible vehicles and drivers for a candidate trip based on suitability,
proximity (deadhead km), fuel efficiency, and driver score.
"""

from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.approval_queue import CopilotApprovalQueueItem
from models.driver_domain import Driver, DriverStatus
from models.expense_domain import Expense, ExpenseStatus
from models.location_tracking import VehicleCurrentLocation
from models.operational_event import EntityType, EventType, OperationalEvent
from models.operational_memory import FindingResolution
from models.trip_domain import Trip, TripStatus
from models.ulip import FastagTollTransaction, ULIPVerificationRecord
from models.vehicle_domain import Vehicle, VehicleStatus
from schemas.pre_trip_intelligence import (
    AssetRecommendationResponse,
    AssetRecommendRequest,
    DriverRecommendationItem,
    SuitabilityStatus,
    VehicleRecommendationItem,
)
from services.deviation_service import haversine_distance
from services.dispatch_suitability_service import DispatchSuitabilityService
from services.trip_intelligence_config import load_company_intelligence_config
from services.vehicle_intelligence import VehicleIntelligence

logger = logging.getLogger("fleetguard.dispatch_recommender")

_ACTIVE_TRIP_STATUS_VALUES = frozenset({
    TripStatus.IN_PROGRESS.value,
    TripStatus.ASSIGNED.value,
    TripStatus.ACCEPTED.value,
    TripStatus.PAUSED.value,
    TripStatus.DELAYED.value,
    TripStatus.ON_HOLD.value,
    "IN_TRANSIT",
})
_HEAVY_REQUIREMENT_CLASSES = frozenset({
    "HMV",
    "TRANS",
    "HGV",
    "HTV",
    "HEAVY_DUTY",
    "TRAILER",
    "TANKER",
})
_SARATHI_HEAVY_ENDORSEMENTS = frozenset({"TRANS", "HMV", "HGV", "HTV"})
_EXPIRED_STATUS_WORDS = frozenset({"EXPIRED", "SUSPENDED", "REVOKED", "CANCELLED", "BLACKLISTED"})


class ScoreBreakdown(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proximity_score: float = Field(..., ge=0.0, le=35.0)
    lane_margin_score: float = Field(..., ge=0.0, le=30.0)
    compliance_score: float = Field(..., ge=0.0, le=20.0)
    reliability_score: float = Field(..., ge=0.0, le=15.0)
    deadhead_km: Optional[float] = Field(default=None, ge=0.0)
    avg_lane_margin_inr: Optional[float] = None
    compliance_status: str
    warnings: List[str] = Field(default_factory=list)


class DispatchCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rank: int = Field(..., ge=1)
    vehicle_id: int
    vehicle_reg: str
    driver_id: int
    driver_name: str
    total_score: float = Field(..., ge=0.0, le=100.0)
    breakdown: ScoreBreakdown
    citation_event_ids: List[str] = Field(default_factory=list)


class ExcludedCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_type: Literal["vehicle", "driver"]
    label: str
    reason: str
    deadhead_km: Optional[float] = None


class DispatchRecommendationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    origin_city: str
    destination_city: str
    recommendations: List[DispatchCandidate] = Field(default_factory=list)
    excluded_nearby: List[ExcludedCandidate] = Field(default_factory=list)


def _unwrap_session(db_or_uow: Any) -> AsyncSession:
    session = getattr(db_or_uow, "session", None) or getattr(db_or_uow, "_session", None)
    return session if session is not None else db_or_uow


def _to_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_iso_date(value: Any) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def _norm_city(value: Optional[str]) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _is_heavy_requirement(cls_name: Optional[str]) -> bool:
    if not cls_name:
        return False
    norm = str(cls_name).strip().upper()
    return norm in _HEAVY_REQUIREMENT_CLASSES or "HEAVY" in norm or "TANKER" in norm or "TRAILER" in norm


class DispatchRecommenderService:
    def __init__(self, db: Any, company_id: Optional[int] = None):
        self.db = _unwrap_session(db)
        self.company_id = int(company_id) if company_id is not None else None
        self.suitability = DispatchSuitabilityService(self.db)

    async def recommend_assets(
        self, req: AssetRecommendRequest, company_id: int
    ) -> AssetRecommendationResponse:
        cfg = await load_company_intelligence_config(self.db, company_id)
        veh_intel = VehicleIntelligence(self.db, cfg)

        # Resolve effective fuel price once
        from services.pre_trip_intelligence import PreTripIntelligenceService
        pti = PreTripIntelligenceService(self.db)
        eff_fuel_price, _, _, _ = await pti._get_effective_fuel_price(company_id, default_price=cfg.default_fuel_price_per_liter)

        # Fetch all active vehicles and drivers for company
        v_res = await self.db.execute(
            select(Vehicle).where(Vehicle.company_id == company_id, Vehicle.status == VehicleStatus.ACTIVE)
        )
        vehicles = list(v_res.scalars().all())

        d_res = await self.db.execute(
            select(Driver).where(Driver.company_id == company_id, Driver.status == DriverStatus.ACTIVE)
        )
        drivers = list(d_res.scalars().all())

        # Fetch live locations for deadhead calculation
        v_locs: dict[int, tuple[float, float]] = {}
        if vehicles and req.origin_lat is not None and req.origin_lng is not None:
            loc_res = await self.db.execute(
                select(VehicleCurrentLocation).where(
                    VehicleCurrentLocation.vehicle_id.in_([v.id for v in vehicles])
                )
            )
            for vl in loc_res.scalars().all():
                if vl.latitude is not None and vl.longitude is not None:
                    v_locs[vl.vehicle_id] = (vl.latitude, vl.longitude)

        vehicle_items: List[VehicleRecommendationItem] = []
        for v in vehicles:
            suit = await self.suitability.evaluate_dispatch_suitability(
                company_id=company_id,
                vehicle_id=v.id,
                planned_start=req.planned_start_time,
                planned_end=req.planned_end_time,
                route_distance_km=req.route_distance_km,
                cargo_weight=req.cargo_weight,
                cargo_category=req.cargo_category,
                required_vehicle_class=req.required_vehicle_class,
                cargo_temperature_required=req.cargo_temperature_required,
                enable_compliance_hard_block=cfg.enable_compliance_hard_block,
            )

            # Combined vehicle readiness status (operational + cargo)
            v_status = suit.vehicle_suitability.status
            c_status = suit.cargo_suitability.status
            if v_status == SuitabilityStatus.UNSUITABLE or c_status == SuitabilityStatus.UNSUITABLE:
                combined_status = SuitabilityStatus.UNSUITABLE
            elif v_status == SuitabilityStatus.MARGINAL or c_status == SuitabilityStatus.MARGINAL:
                combined_status = SuitabilityStatus.MARGINAL
            else:
                combined_status = SuitabilityStatus.SUITABLE

            reasons = list(dict.fromkeys(suit.vehicle_suitability.reasons + suit.cargo_suitability.reasons))

            mileage, _ = await veh_intel.get_mileage_estimate(v.id, cargo_weight=req.cargo_weight, vehicle=v)
            est_mileage = mileage or cfg.default_fuel_efficiency_kmpl
            est_fuel_cost = (
                round((req.route_distance_km / est_mileage) * eff_fuel_price, 2)
                if req.route_distance_km and est_mileage > 0
                else None
            )

            deadhead_km: Optional[float] = None
            if v.id in v_locs and req.origin_lat is not None and req.origin_lng is not None:
                deadhead_m = haversine_distance(v_locs[v.id][0], v_locs[v.id][1], req.origin_lat, req.origin_lng)
                deadhead_km = round(deadhead_m / 1000.0, 1)

            # Composite score (0-100)
            score = 100.0 if combined_status == SuitabilityStatus.SUITABLE else (
                65.0 if combined_status == SuitabilityStatus.MARGINAL else 15.0
            )
            if deadhead_km is not None:
                # Penalize deadhead distance up to 25 points (e.g. 250km deadhead = -25)
                score -= min(25.0, deadhead_km * 0.1)
            # Reward better mileage slightly (+0 to +10)
            score += min(10.0, max(0.0, (est_mileage - 3.0) * 2.0))
            score = round(max(0.0, min(100.0, score)), 1)

            vehicle_items.append(
                VehicleRecommendationItem(
                    vehicle_id=v.id,
                    registration_number=v.registration_number,
                    vehicle_class=v.vehicle_class,
                    suitability_status=combined_status,
                    score=score,
                    deadhead_km=deadhead_km,
                    estimated_mileage_kmpl=round(est_mileage, 2),
                    estimated_fuel_cost=est_fuel_cost,
                    reasons=reasons[:3],
                )
            )

        vehicle_items.sort(key=lambda x: x.score, reverse=True)

        driver_items: List[DriverRecommendationItem] = []
        for d in drivers:
            suit = await self.suitability.evaluate_dispatch_suitability(
                company_id=company_id,
                driver_id=d.id,
                planned_start=req.planned_start_time,
                planned_end=req.planned_end_time,
                route_distance_km=req.route_distance_km,
                cargo_category=req.cargo_category,
                required_driver_qualification=req.required_driver_qualification,
                enable_compliance_hard_block=cfg.enable_compliance_hard_block,
            )

            d_status = suit.driver_suitability.status
            q_status = suit.qualification_suitability.status
            if d_status == SuitabilityStatus.UNSUITABLE or q_status == SuitabilityStatus.UNSUITABLE:
                combined_status = SuitabilityStatus.UNSUITABLE
            elif d_status == SuitabilityStatus.MARGINAL or q_status == SuitabilityStatus.MARGINAL:
                combined_status = SuitabilityStatus.MARGINAL
            else:
                combined_status = SuitabilityStatus.SUITABLE

            reasons = list(dict.fromkeys(suit.driver_suitability.reasons + suit.qualification_suitability.reasons))
            base = 80.0 if combined_status == SuitabilityStatus.SUITABLE else (
                50.0 if combined_status == SuitabilityStatus.MARGINAL else 10.0
            )
            drv_score = float(getattr(d, "driver_score", 85.0) or 85.0)
            score = round(max(0.0, min(100.0, base + (drv_score - 50.0) * 0.4)), 1)

            driver_items.append(
                DriverRecommendationItem(
                    driver_id=d.id,
                    name=d.name,
                    driver_score=round(drv_score, 1),
                    suitability_status=combined_status,
                    score=score,
                    reasons=reasons[:3],
                )
            )

        driver_items.sort(key=lambda x: x.score, reverse=True)

        return AssetRecommendationResponse(
            vehicles=vehicle_items[:5],
            drivers=driver_items[:5],
        )

    async def recommend(
        self,
        *,
        origin_city: str,
        destination_city: str,
        origin_lat: Optional[float] = None,
        origin_lng: Optional[float] = None,
        required_vehicle_class: Optional[str] = None,
        limit: int = 3,
        company_id: Optional[int] = None,
    ) -> DispatchRecommendationResult:
        """
        Deterministic, local-DB-only vehicle + driver dispatch recommender:
          1. Fail-closed hard gates (availability, VAHAN, SARATHI & heavy endorsement).
          2. Weighted 0-100 scoring (GPS proximity 35, lane margin 30, compliance 20, reliability 15).
          3. Assigned-driver-first pairing with verified OperationalEvent citations.
        Zero external ULIP calls and zero DB mutations.
        """
        cid = int(company_id if company_id is not None else (self.company_id or 0))
        if cid <= 0:
            raise ValueError("company_id is required for DispatchRecommenderService.recommend().")

        now = datetime.now(timezone.utc)
        today = now.date()
        safe_limit = max(1, min(int(limit or 3), 5))
        orig_norm = _norm_city(origin_city)
        dest_norm = _norm_city(destination_city)
        req_heavy = _is_heavy_requirement(required_vehicle_class)

        # 1. Batch-load tenant-scoped vehicles & drivers
        vehicles = list(
            (
                await self.db.execute(
                    select(Vehicle).where(Vehicle.company_id == cid)
                )
            )
            .scalars()
            .all()
        )
        drivers = list(
            (
                await self.db.execute(
                    select(Driver).where(Driver.company_id == cid)
                )
            )
            .scalars()
            .all()
        )

        # Active in-flight trips (zero N+1)
        all_trips = list(
            (
                await self.db.execute(
                    select(Trip).where(Trip.company_id == cid)
                )
            )
            .scalars()
            .all()
        )
        busy_vehicle_ids: set[int] = set()
        busy_driver_ids: set[int] = set()
        completed_trips: List[Trip] = []
        since_180d = now - timedelta(days=180)
        since_90d = now - timedelta(days=90)
        since_30d = now - timedelta(days=30)

        for tr in all_trips:
            st_val = str(tr.status.value if hasattr(tr.status, "value") else tr.status).upper()
            if st_val in _ACTIVE_TRIP_STATUS_VALUES:
                if tr.vehicle_id is not None:
                    busy_vehicle_ids.add(int(tr.vehicle_id))
                if tr.driver_id is not None:
                    busy_driver_ids.add(int(tr.driver_id))
            elif st_val == TripStatus.COMPLETED.value and tr.vehicle_id is not None:
                ref_dt = _to_utc(tr.actual_end_time or tr.actual_start_time or tr.planned_start_time)
                if ref_dt is None or ref_dt >= since_180d:
                    completed_trips.append(tr)

        # Latest GPS locations per vehicle
        veh_ids = [v.id for v in vehicles]
        latest_loc_by_vid: Dict[int, VehicleCurrentLocation] = {}
        if veh_ids:
            loc_rows = list(
                (
                    await self.db.execute(
                        select(VehicleCurrentLocation).where(
                            VehicleCurrentLocation.vehicle_id.in_(veh_ids)
                        )
                    )
                )
                .scalars()
                .all()
            )
            for vl in loc_rows:
                prev = latest_loc_by_vid.get(vl.vehicle_id)
                cur_ts = _to_utc(vl.last_timestamp)
                prev_ts = _to_utc(prev.last_timestamp) if prev else None
                if prev is None or (cur_ts is not None and (prev_ts is None or cur_ts > prev_ts)):
                    latest_loc_by_vid[vl.vehicle_id] = vl

        def _vehicle_deadhead(vid: int) -> Tuple[Optional[float], bool, bool]:
            loc = latest_loc_by_vid.get(vid)
            if loc is None or loc.latitude is None or loc.longitude is None:
                return None, False, False
            ts = _to_utc(loc.last_event_at or loc.last_timestamp)
            stale = ts is None or (now - ts).total_seconds() > 86400.0
            if origin_lat is None or origin_lng is None:
                return None, True, stale
            dist_km = round(
                haversine_distance(loc.latitude, loc.longitude, origin_lat, origin_lng) / 1000.0,
                2,
            )
            return dist_km, True, stale

        # Latest local VAHAN & SARATHI snapshots (zero live HTTP calls)
        ulip_rows = list(
            (
                await self.db.execute(
                    select(ULIPVerificationRecord)
                    .where(ULIPVerificationRecord.company_id == cid)
                    .order_by(desc(ULIPVerificationRecord.fetched_at))
                )
            )
            .scalars()
            .all()
        )
        vahan_by_vid: Dict[int, ULIPVerificationRecord] = {}
        sarathi_by_did: Dict[int, ULIPVerificationRecord] = {}
        for rec in ulip_rows:
            src = str(rec.source or "").upper()
            etype = str(rec.entity_type or "").lower()
            if src == "VAHAN" and etype == "vehicle" and rec.entity_id not in vahan_by_vid:
                vahan_by_vid[rec.entity_id] = rec
            elif src == "SARATHI" and etype == "driver" and rec.entity_id not in sarathi_by_did:
                sarathi_by_did[rec.entity_id] = rec

        excluded_raw: List[ExcludedCandidate] = []

        def _vahan_gate(v: Vehicle) -> Tuple[bool, Optional[str], Optional[int], bool]:
            """Return (eligible, exclusion_reason, min_days_remaining, has_record)."""
            rec = vahan_by_vid.get(v.id)
            if rec is None:
                return True, None, None, False
            payload = dict(rec.verified_payload or {})
            rc_status = str(payload.get("rc_status") or "").strip().upper()
            permit_dt = _parse_iso_date(payload.get("permit_upto"))
            fitness_dt = _parse_iso_date(payload.get("fitness_upto"))
            insurance_dt = _parse_iso_date(payload.get("insurance_upto"))
            pucc_dt = _parse_iso_date(payload.get("pucc_upto"))
            exp_dt = _parse_iso_date(rec.expires_at)

            if permit_dt is not None and permit_dt < today:
                return False, "VAHAN permit expired", -1, True
            if fitness_dt is not None and fitness_dt < today:
                return False, "VAHAN fitness expired", -1, True
            if insurance_dt is not None and insurance_dt < today:
                return False, "VAHAN insurance expired", -1, True
            if rec.status == "EXPIRED" or rc_status in _EXPIRED_STATUS_WORDS or (
                exp_dt is not None and exp_dt < today
            ):
                return False, "VAHAN compliance expired", -1, True

            dates = [d for d in (permit_dt, fitness_dt, insurance_dt, pucc_dt, exp_dt) if d is not None]
            min_days = min((d - today).days for d in dates) if dates else (
                15 if rec.status == "EXPIRING_SOON" else 60
            )
            return True, None, min_days, True

        def _sarathi_gate(d: Driver) -> Tuple[bool, Optional[str], Optional[int], bool, bool]:
            """Return (eligible, exclusion_reason, min_days_remaining, has_heavy_class, has_record)."""
            rec = sarathi_by_did.get(d.id)
            if rec is None:
                if req_heavy:
                    return False, "SARATHI missing TRANS/HMV endorsement", None, False, False
                return True, None, None, False, False

            payload = dict(rec.verified_payload or {})
            dl_status = str(payload.get("dl_status") or "").strip().upper()
            val_tr = _parse_iso_date(payload.get("validity_tr"))
            val_nt = _parse_iso_date(payload.get("validity_nt"))
            exp_dt = _parse_iso_date(rec.expires_at)
            classes = {str(c).strip().upper() for c in (payload.get("vehicle_classes") or []) if str(c).strip()}
            has_heavy = bool(classes & _SARATHI_HEAVY_ENDORSEMENTS)

            if rec.status == "EXPIRED" or dl_status in _EXPIRED_STATUS_WORDS or any(
                dt is not None and dt < today for dt in (val_tr, val_nt, exp_dt)
            ):
                return False, "SARATHI DL expired", -1, has_heavy, True
            if req_heavy and not has_heavy:
                return False, "SARATHI missing TRANS/HMV endorsement", None, has_heavy, True
            if rec.status == "MISMATCH":
                return False, "SARATHI missing TRANS/HMV endorsement", None, has_heavy, True

            dates = [dt for dt in (val_tr, val_nt, exp_dt) if dt is not None]
            min_days = min((dt - today).days for dt in dates) if dates else (
                15 if rec.status == "EXPIRING_SOON" else 60
            )
            return True, None, min_days, has_heavy, True

        # Filter vehicles through hard availability + VAHAN gates
        eligible_vehicles: List[Tuple[Vehicle, Optional[int], bool]] = []
        for v in vehicles:
            dist_km, _, _ = _vehicle_deadhead(v.id)
            v_status = str(v.status.value if hasattr(v.status, "value") else v.status).upper()
            if v.id in busy_vehicle_ids:
                excluded_raw.append(
                    ExcludedCandidate(
                        entity_type="vehicle",
                        label=v.registration_number,
                        reason="Vehicle currently on active trip",
                        deadhead_km=dist_km,
                    )
                )
                continue
            if v_status == VehicleStatus.MAINTENANCE.value:
                excluded_raw.append(
                    ExcludedCandidate(
                        entity_type="vehicle",
                        label=v.registration_number,
                        reason="Vehicle in maintenance",
                        deadhead_km=dist_km,
                    )
                )
                continue
            if v_status != VehicleStatus.ACTIVE.value:
                excluded_raw.append(
                    ExcludedCandidate(
                        entity_type="vehicle",
                        label=v.registration_number,
                        reason=f"Vehicle status {v_status}",
                        deadhead_km=dist_km,
                    )
                )
                continue

            v_ok, v_reason, v_min_days, v_has_rec = _vahan_gate(v)
            if not v_ok:
                excluded_raw.append(
                    ExcludedCandidate(
                        entity_type="vehicle",
                        label=v.registration_number,
                        reason=v_reason or "VAHAN compliance failed",
                        deadhead_km=dist_km,
                    )
                )
                continue
            eligible_vehicles.append((v, v_min_days, v_has_rec))

        # Filter drivers through hard availability + SARATHI gates
        eligible_drivers: Dict[int, Tuple[Driver, Optional[int], bool, bool]] = {}
        for d in drivers:
            d_status = str(d.status.value if hasattr(d.status, "value") else d.status).upper()
            if d.id in busy_driver_ids:
                excluded_raw.append(
                    ExcludedCandidate(
                        entity_type="driver",
                        label=d.name,
                        reason="Driver currently on active trip",
                        deadhead_km=None,
                    )
                )
                continue
            if d_status != DriverStatus.ACTIVE.value:
                continue

            d_ok, d_reason, d_min_days, d_heavy, d_has_rec = _sarathi_gate(d)
            if not d_ok:
                excluded_raw.append(
                    ExcludedCandidate(
                        entity_type="driver",
                        label=d.name,
                        reason=d_reason or "SARATHI compliance failed",
                        deadhead_km=None,
                    )
                )
                continue
            eligible_drivers[d.id] = (d, d_min_days, d_heavy, d_has_rec)

        if not eligible_vehicles or not eligible_drivers:
            excluded_raw.sort(key=lambda e: (e.deadhead_km is None, e.deadhead_km or 0.0, 0 if e.entity_type == "vehicle" else 1))
            return DispatchRecommendationResult(
                origin_city=origin_city,
                destination_city=destination_city,
                recommendations=[],
                excluded_nearby=excluded_raw[:3],
            )

        # 2a. Historical lane/overall trip margins across completed trips (single batch Expense lookup)
        comp_trip_ids = [t.id for t in completed_trips]
        approved_exp_by_trip: Dict[int, float] = {}
        if comp_trip_ids:
            exp_rows = list(
                (
                    await self.db.execute(
                        select(Expense).where(
                            Expense.company_id == cid,
                            Expense.trip_id.in_(comp_trip_ids),
                            Expense.status == ExpenseStatus.APPROVED,
                        )
                    )
                )
                .scalars()
                .all()
            )
            for exp in exp_rows:
                if exp.trip_id is not None:
                    amt = float(exp.approved_amount if exp.approved_amount is not None else exp.amount or 0.0)
                    approved_exp_by_trip[exp.trip_id] = approved_exp_by_trip.get(exp.trip_id, 0.0) + amt

        # Batch-resolve OperationalEvents for completed trips (TRIP_COMPLETED)
        trip_event_map: Dict[int, str] = {}
        if completed_trips:
            entity_keys = set()
            for tr in completed_trips:
                if tr.trip_id:
                    entity_keys.add(str(tr.trip_id))
                entity_keys.add(str(tr.id))
            ev_rows = (
                await self.db.execute(
                    select(OperationalEvent.id, OperationalEvent.entity_id)
                    .where(
                        OperationalEvent.company_id == cid,
                        OperationalEvent.entity_type == EntityType.TRIP,
                        OperationalEvent.event_type == EventType.TRIP_COMPLETED,
                        OperationalEvent.entity_id.in_(entity_keys),
                    )
                    .order_by(desc(OperationalEvent.occurred_at))
                )
            ).all()
            ev_by_key: Dict[str, str] = {}
            for r in ev_rows:
                k = str(r.entity_id)
                if k not in ev_by_key:
                    ev_by_key[k] = str(r.id)
            for tr in completed_trips:
                ev_str = ev_by_key.get(str(tr.trip_id or "")) or ev_by_key.get(str(tr.id))
                if not ev_str and tr.origin_type == "verified_event" and tr.origin_id:
                    try:
                        ev_str = str(uuid.UUID(str(tr.origin_id)))
                    except (ValueError, TypeError):
                        ev_str = None
                if ev_str:
                    trip_event_map[tr.id] = ev_str

        # Compute lane margin (180d) or fallback vehicle margin (90d) for each eligible vehicle
        elig_vids = [v.id for v, _, _ in eligible_vehicles]
        avg_margin_by_vid: Dict[int, Optional[float]] = {}
        trip_citations_by_vid: Dict[int, List[str]] = {}

        for vid in elig_vids:
            lane_vals: List[float] = []
            lane_cits: List[str] = []
            overall_vals: List[float] = []
            overall_cits: List[str] = []
            for tr in completed_trips:
                if tr.vehicle_id != vid:
                    continue
                if tr.revenue is not None:
                    cost = approved_exp_by_trip.get(tr.id)
                    if cost is None:
                        cost = float(tr.planned_cost or 0.0)
                    margin = float(tr.revenue) - cost
                elif tr.expected_profit is not None:
                    margin = float(tr.expected_profit)
                else:
                    continue

                cit_id = trip_event_map.get(tr.id)
                t_orig = _norm_city(tr.origin_location)
                t_dest = _norm_city(tr.destination_location)
                is_corridor = bool(
                    orig_norm
                    and dest_norm
                    and (orig_norm == t_orig or orig_norm in t_orig or t_orig in orig_norm)
                    and (dest_norm == t_dest or dest_norm in t_dest or t_dest in dest_norm)
                )
                if is_corridor:
                    lane_vals.append(margin)
                    if cit_id:
                        lane_cits.append(cit_id)
                else:
                    ref_dt = _to_utc(tr.actual_end_time or tr.actual_start_time or tr.planned_start_time)
                    if ref_dt is None or ref_dt >= since_90d:
                        overall_vals.append(margin)
                        if cit_id:
                            overall_cits.append(cit_id)

            if lane_vals:
                avg_margin_by_vid[vid] = round(sum(lane_vals) / len(lane_vals), 2)
                trip_citations_by_vid[vid] = lane_cits[:3]
            elif overall_vals:
                avg_margin_by_vid[vid] = round(sum(overall_vals) / len(overall_vals), 2)
                trip_citations_by_vid[vid] = overall_cits[:3]
            else:
                avg_margin_by_vid[vid] = None
                trip_citations_by_vid[vid] = []

        valid_margins = [m for m in avg_margin_by_vid.values() if m is not None]
        min_margin = min(valid_margins) if valid_margins else None
        max_margin = max(valid_margins) if valid_margins else None

        # 2b. Reliability penalties in last 30d (GHOST_TOLL + unresolved Watchtower incidents)
        ghost_tolls_by_vid: Dict[int, int] = {}
        if elig_vids:
            toll_rows = list(
                (
                    await self.db.execute(
                        select(FastagTollTransaction.vehicle_id).where(
                            FastagTollTransaction.company_id == cid,
                            FastagTollTransaction.vehicle_id.in_(elig_vids),
                            FastagTollTransaction.reconciliation_status == "GHOST_TOLL",
                            FastagTollTransaction.crossed_at >= since_30d,
                        )
                    )
                ).all()
            )
            for row in toll_rows:
                ghost_tolls_by_vid[row.vehicle_id] = ghost_tolls_by_vid.get(row.vehicle_id, 0) + 1

        incidents_by_vid: Dict[int, int] = {}
        incidents_by_did: Dict[int, int] = {}
        pending_incidents = list(
            (
                await self.db.execute(
                    select(CopilotApprovalQueueItem).where(
                        CopilotApprovalQueueItem.company_id == cid,
                        CopilotApprovalQueueItem.submission_type == "INCIDENT_REPORT",
                        CopilotApprovalQueueItem.status == "PENDING",
                        CopilotApprovalQueueItem.created_at >= since_30d,
                    )
                )
            )
            .scalars()
            .all()
        )
        for inc in pending_incidents:
            if inc.vehicle_id is not None:
                incidents_by_vid[inc.vehicle_id] = incidents_by_vid.get(inc.vehicle_id, 0) + 1
            elif inc.driver_id is not None:
                incidents_by_did[inc.driver_id] = incidents_by_did.get(inc.driver_id, 0) + 1

        # Also check unresolved Watchtower OperationalEvents (FUEL_DRAINED / FUEL_ALERT_TRIGGERED / VALIDATION_FAILED)
        if elig_vids:
            alert_ev_rows = (
                await self.db.execute(
                    select(OperationalEvent.entity_id, OperationalEvent.event_type)
                    .where(
                        OperationalEvent.company_id == cid,
                        OperationalEvent.entity_type == EntityType.VEHICLE,
                        OperationalEvent.entity_id.in_([str(vid) for vid in elig_vids]),
                        OperationalEvent.event_type.in_([
                            EventType.FUEL_DRAINED,
                            EventType.FUEL_ALERT_TRIGGERED,
                            EventType.VALIDATION_FAILED,
                        ]),
                        OperationalEvent.occurred_at >= since_30d,
                    )
                )
            ).all()
            resolved_keys = {
                r.finding_key
                for r in (
                    await self.db.execute(
                        select(FindingResolution).where(
                            FindingResolution.company_id == cid,
                            FindingResolution.status == "RESOLVED",
                        )
                    )
                )
                .scalars()
                .all()
            }
            for row in alert_ev_rows:
                vid_str = str(row.entity_id)
                if vid_str.isdigit():
                    vid_int = int(vid_str)
                    if any(k.endswith(f":{vid_int}") or f":{vid_int}:" in k for k in resolved_keys):
                        continue
                    incidents_by_vid[vid_int] = incidents_by_vid.get(vid_int, 0) + 1

        # 3. Pair vehicles & drivers (assigned eligible driver first, then top unassigned eligible drivers)
        available_driver_ids = set(eligible_drivers.keys())
        pairings: List[Tuple[Vehicle, Optional[int], bool, Driver, Optional[int], bool]] = []

        # Helper to sort unassigned drivers by readiness & driver_score
        def _driver_rank_key(did: int) -> Tuple[float, float]:
            drv, d_days, _, d_has_rec = eligible_drivers[did]
            comp_bonus = 20.0 if (d_has_rec and (d_days is None or d_days > 30)) else 10.0
            return (comp_bonus + float(getattr(drv, "driver_score", 85.0) or 85.0), -did)

        unpaired_vehicles: List[Tuple[Vehicle, Optional[int], bool]] = []
        for v, v_days, v_has_rec in eligible_vehicles:
            veh_needs_heavy = req_heavy or _is_heavy_requirement(v.vehicle_class)
            assigned_did = v.assigned_driver_id
            if assigned_did and assigned_did in available_driver_ids:
                drv, d_days, d_heavy, d_has_rec = eligible_drivers[assigned_did]
                if veh_needs_heavy and d_has_rec and not d_heavy:
                    excluded_raw.append(
                        ExcludedCandidate(
                            entity_type="driver",
                            label=drv.name,
                            reason="SARATHI missing TRANS/HMV endorsement",
                            deadhead_km=None,
                        )
                    )
                    unpaired_vehicles.append((v, v_days, v_has_rec))
                else:
                    available_driver_ids.remove(assigned_did)
                    pairings.append((v, v_days, v_has_rec, drv, d_days, d_has_rec))
            else:
                unpaired_vehicles.append((v, v_days, v_has_rec))

        for v, v_days, v_has_rec in unpaired_vehicles:
            veh_needs_heavy = req_heavy or _is_heavy_requirement(v.vehicle_class)
            compatible_dids = [
                did
                for did in available_driver_ids
                if not (veh_needs_heavy and eligible_drivers[did][3] and not eligible_drivers[did][2])
            ]
            if not compatible_dids:
                if veh_needs_heavy:
                    existing_excluded_labels = {(e.entity_type, e.label) for e in excluded_raw}
                    for did in available_driver_ids:
                        drv_obj, _, d_heavy_flag, d_has_rec_flag = eligible_drivers[did]
                        if d_has_rec_flag and not d_heavy_flag and ("driver", drv_obj.name) not in existing_excluded_labels:
                            excluded_raw.append(
                                ExcludedCandidate(
                                    entity_type="driver",
                                    label=drv_obj.name,
                                    reason="SARATHI missing TRANS/HMV endorsement",
                                    deadhead_km=None,
                                )
                            )
                            existing_excluded_labels.add(("driver", drv_obj.name))
                continue
            best_did = max(compatible_dids, key=_driver_rank_key)
            available_driver_ids.remove(best_did)
            drv, d_days, _, d_has_rec = eligible_drivers[best_did]
            pairings.append((v, v_days, v_has_rec, drv, d_days, d_has_rec))

        # Score all valid pairings deterministically
        scored_candidates: List[DispatchCandidate] = []
        for v, v_days, v_has_rec, drv, d_days, d_has_rec in pairings:
            warnings: List[str] = []
            dist_km, has_gps, is_stale = _vehicle_deadhead(v.id)

            # 1. GPS Proximity / Deadhead (35 pts)
            if origin_lat is not None and origin_lng is not None:
                if has_gps and dist_km is not None:
                    if dist_km <= 25.0:
                        prox = 35.0
                    elif dist_km >= 300.0:
                        prox = 0.0
                    else:
                        prox = 35.0 * (300.0 - dist_km) / (300.0 - 25.0)
                    if is_stale:
                        prox = max(0.0, prox - 10.0)
                        warnings.append("GPS location stale (>24h)")
                else:
                    prox = 0.0
                    warnings.append("No live GPS position on file")
            else:
                prox = 17.5
                if has_gps and is_stale:
                    warnings.append("Last GPS ping stale (>24h)")
            prox = round(max(0.0, min(35.0, prox)), 2)

            # 2. Historical Lane Margin (30 pts)
            avg_m = avg_margin_by_vid.get(v.id)
            if min_margin is None or max_margin is None or avg_m is None:
                margin_score = 15.0
            elif max_margin == min_margin:
                margin_score = 30.0 if avg_m > 0 else (0.0 if avg_m < 0 else 15.0)
            else:
                margin_score = round(30.0 * (avg_m - min_margin) / (max_margin - min_margin), 2)
            margin_score = round(max(0.0, min(30.0, margin_score)), 2)

            # 3. Compliance Buffer (20 pts)
            v_rec = vahan_by_vid.get(v.id)
            d_rec = sarathi_by_did.get(drv.id)
            known_days = [d for d in (v_days, d_days) if d is not None]
            expiring_soon = (
                (v_rec is not None and v_rec.status == "EXPIRING_SOON")
                or (d_rec is not None and d_rec.status == "EXPIRING_SOON")
                or any(d <= 30 for d in known_days)
            )
            if expiring_soon:
                comp_score = 10.0
                comp_status = "EXPIRING_SOON"
                if any(d <= 15 for d in known_days) or (
                    (v_rec and v_rec.status == "EXPIRING_SOON")
                    or (d_rec and d_rec.status == "EXPIRING_SOON")
                ):
                    warnings.append("VAHAN/SARATHI document expiring within 15 days — schedule renewal")
            elif not v_has_rec or not d_has_rec:
                comp_score = 10.0
                comp_status = "UNVERIFIED"
                warnings.append("ULIP compliance record missing for truck or driver")
            else:
                comp_score = 20.0
                comp_status = "VALID"

            # 4. Operational Reliability (15 pts)
            ghost_cnt = ghost_tolls_by_vid.get(v.id, 0)
            inc_cnt = incidents_by_vid.get(v.id, 0) + incidents_by_did.get(drv.id, 0)
            rel_score = round(max(0.0, 15.0 - 5.0 * (ghost_cnt + inc_cnt)), 2)
            if ghost_cnt > 0:
                warnings.append(f"{ghost_cnt} ghost toll alert(s) in last 30d")
            if inc_cnt > 0:
                warnings.append(f"{inc_cnt} unresolved incident(s) in last 30d")

            total_score = round(max(0.0, min(100.0, prox + margin_score + comp_score + rel_score)), 2)

            # Deduplicated citations (VAHAN + SARATHI + settled/completed Trip OES IDs)
            cit_ids: List[str] = []
            seen_cits: set[str] = set()
            for raw_cid in (
                v_rec.operational_event_id if v_rec else None,
                d_rec.operational_event_id if d_rec else None,
                *(trip_citations_by_vid.get(v.id) or []),
            ):
                if raw_cid:
                    s_cid = str(raw_cid)
                    if s_cid not in seen_cits:
                        seen_cits.add(s_cid)
                        cit_ids.append(s_cid)

            scored_candidates.append(
                DispatchCandidate(
                    rank=1,
                    vehicle_id=v.id,
                    vehicle_reg=v.registration_number,
                    driver_id=drv.id,
                    driver_name=drv.name,
                    total_score=total_score,
                    breakdown=ScoreBreakdown(
                        proximity_score=prox,
                        lane_margin_score=margin_score,
                        compliance_score=comp_score,
                        reliability_score=rel_score,
                        deadhead_km=dist_km,
                        avg_lane_margin_inr=avg_m,
                        compliance_status=comp_status,
                        warnings=warnings,
                    ),
                    citation_event_ids=cit_ids,
                )
            )

        scored_candidates.sort(
            key=lambda c: (
                -c.total_score,
                c.breakdown.deadhead_km is None,
                c.breakdown.deadhead_km or 0.0,
                c.vehicle_id,
            )
        )
        top_candidates = [
            cand.model_copy(update={"rank": idx + 1})
            for idx, cand in enumerate(scored_candidates[:safe_limit])
        ]

        excluded_raw.sort(
            key=lambda e: (
                e.deadhead_km is None,
                e.deadhead_km or 0.0,
                0 if e.entity_type == "vehicle" else 1,
            )
        )

        return DispatchRecommendationResult(
            origin_city=origin_city,
            destination_city=destination_city,
            recommendations=top_candidates,
            excluded_nearby=excluded_raw[:3],
        )
