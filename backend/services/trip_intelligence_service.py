"""
FleetGuard — Trip Intelligence Service

Core intelligence engine that computes profitability analysis, anomaly
detection, efficiency scoring, historical comparison, and actionable
insights for a single trip.

Design principles:
  • Never fabricates data — returns None or "Data unavailable" markers
  • Distinguishes actual values from estimates (is_estimate flag)
  • All calculations from real trip + expense + fuel data
  • Modular: each section is an independent method
  • Extensible: new data sources slot in without restructuring
"""

from __future__ import annotations

import logging
from typing import Optional, Sequence, List
from datetime import datetime

from infrastructure.uow import AbstractUnitOfWork
from models.trip_domain import Trip, TripStatus
from models.expense_domain import Expense, ExpenseStatus
from models.fuel_domain import FuelTransaction
from schemas.trip_intelligence import (
    TripIntelligenceResponse,
    FinancialSummary,
    CostBreakdownItem,
    PlannedVsActualItem,
    ProfitLossContributor,
    TripEfficiencyScore,
    EfficiencySubScore,
    HistoricalComparison,
    Insight,
    EvidenceRef,
    Recommendation,
    InsightSeverity,
    InsightType,
    DataQuality,
)

logger = logging.getLogger("fleetguard.trip_intelligence")


# Thresholds for anomaly detection
FUEL_VARIANCE_WARNING_PCT = 8.0
FUEL_VARIANCE_CRITICAL_PCT = 15.0
DURATION_VARIANCE_WARNING_PCT = 15.0
DURATION_VARIANCE_CRITICAL_PCT = 30.0
DISTANCE_VARIANCE_WARNING_PCT = 10.0
EXPENSE_VARIANCE_WARNING_PCT = 15.0
COST_VARIANCE_WARNING_PCT = 10.0

# Category display labels
CATEGORY_LABELS = {
    "FUEL": "Fuel",
    "MAINTENANCE": "Maintenance",
    "TYRE": "Tyre",
    "TOLL": "Toll",
    "PARKING": "Parking",
    "SALARY": "Driver Salary",
    "ALLOWANCE": "Driver Allowance",
    "PENALTY": "Penalty/Fine",
    "LOADING": "Loading",
    "UNLOADING": "Unloading",
    "DRIVER_ADVANCE": "Driver Advance",
    "DETENTION": "Detention",
    "MISCELLANEOUS": "Miscellaneous",
}


class TripIntelligenceService:
    """
    Computes Trip Intelligence for a single trip.
    Orchestrates data gathering and delegates to calculation methods.
    """

    def __init__(self, uow: AbstractUnitOfWork):
        self.uow = uow

    def _get_db_session(self):
        return getattr(self.uow, "session", None) or getattr(self.uow, "_session", None)

    async def compute_intelligence(self, trip: Trip) -> TripIntelligenceResponse:
        """
        Main entry point: gather data, compute all sections, return response.
        """
        # ── Gather data ──────────────────────────────────────────
        session = self._get_db_session()
        from services.trip_intelligence_config import load_company_intelligence_config
        cfg = await load_company_intelligence_config(session, trip.company_id)

        expenses = await self._get_trip_expenses(trip)
        fuel_transactions = await self._get_trip_fuel_transactions(trip)
        route_deviations = await self._get_trip_route_deviations(trip)
        fuel_telemetry = await self._get_trip_fuel_telemetry(trip)
        tyre_wear = await self._get_installed_tyre_wear_estimate(trip)
        has_backhaul = await self._check_post_trip_backhaul(trip) if cfg.enable_empty_return_analysis else True
        historical_vehicle_trips = await self._get_historical_trips_by_vehicle(trip)
        historical_driver_trips = await self._get_historical_trips_by_driver(trip)
        historical_route_trips = self._filter_same_route_trips(
            historical_vehicle_trips + historical_driver_trips, trip
        )

        # Track which data sources were used
        data_sources: List[str] = ["trip_record"]
        if expenses:
            data_sources.append("expense_records")
        if fuel_transactions:
            data_sources.append("fuel_transactions")
        if fuel_telemetry.get("log_count", 0) > 0:
            data_sources.append("fuel_sensor_logs")
        if tyre_wear.get("tyre_count", 0) > 0:
            data_sources.append("tyre_lifecycle")
        if route_deviations:
            data_sources.append("route_deviations")
        if historical_vehicle_trips:
            data_sources.append("vehicle_trip_history")
        if historical_driver_trips:
            data_sources.append("driver_trip_history")

        # ── Compute sections ─────────────────────────────────────
        active_expenses = [e for e in expenses if e.status == ExpenseStatus.APPROVED]
        if not active_expenses and expenses:
            # If no expenses approved yet, use submitted/pending expenses as estimate
            active_expenses = [e for e in expenses if e.status != ExpenseStatus.REJECTED]

        # Fetch actual historical expenses for historical comparison
        all_hist_trips = {t.id: t for t in historical_vehicle_trips + historical_driver_trips}
        hist_costs = await self._get_historical_trip_costs(list(all_hist_trips.values()))

        financial_summary = self._compute_financial_summary(trip, active_expenses)
        cost_breakdown = self._compute_cost_breakdown(active_expenses, trip.revenue)
        planned_vs_actual = self._compute_planned_vs_actual(trip, active_expenses, fuel_transactions)
        insights = self._generate_insights(
            trip, active_expenses, fuel_transactions, historical_vehicle_trips, hist_costs,
            route_deviations, fuel_telemetry=fuel_telemetry, has_backhaul=has_backhaul, cfg=cfg,
        )
        profit_loss_contributors = self._compute_profit_loss_contributors(
            trip, active_expenses, insights, tyre_wear=tyre_wear
        )
        efficiency_score = self._compute_efficiency_score(
            trip, active_expenses, fuel_transactions, financial_summary, route_deviations
        )
        historical_comparisons = self._compute_historical_comparisons(
            trip, active_expenses, historical_vehicle_trips, historical_driver_trips, historical_route_trips, hist_costs
        )
        recommendations = self._generate_recommendations(insights)

        # Original Expectation & Outcome
        original_expectation = self._build_original_expectation(trip)
        recommendation_outcome = None
        if trip.status == TripStatus.COMPLETED and original_expectation and original_expectation.has_data:
            recommendation_outcome = self._compute_recommendation_outcome(trip, financial_summary.net_profit)

        # Overall data quality
        data_quality = self._assess_data_quality(trip, active_expenses, fuel_transactions)

        return TripIntelligenceResponse(
            trip_id=trip.id,
            trip_business_id=trip.trip_id,
            trip_status=trip.status.value,
            financial_summary=financial_summary,
            cost_breakdown=cost_breakdown,
            planned_vs_actual=planned_vs_actual,
            profit_loss_contributors=profit_loss_contributors,
            efficiency_score=efficiency_score,
            insights=insights,
            historical_comparisons=historical_comparisons,
            recommendations=recommendations,
            original_expectation=original_expectation,
            recommendation_outcome=recommendation_outcome,
            data_quality=data_quality,
            data_sources_used=data_sources,
        )

    def _build_original_expectation(self, trip: Trip):
        from schemas.trip_intelligence import OriginalExpectation
        has_data = trip.expected_profit is not None or trip.expected_revenue is not None
        if not has_data and not trip.intelligence_snapshot:
             return None
        return OriginalExpectation(
            revenue=trip.expected_revenue,
            cost=trip.expected_cost,
            profit=trip.expected_profit,
            margin_pct=trip.expected_margin,
            recommendation=trip.recommendation_decision,
            confidence=trip.confidence_level,
            version=trip.intelligence_version,
            has_data=True
        )

    @staticmethod
    def _compute_recommendation_outcome(trip: Trip, actual_profit: Optional[float]) -> Optional[str]:
        expected = trip.expected_profit
        if expected is None and trip.intelligence_snapshot:
            expected = trip.intelligence_snapshot.get("expected_profit")

        if expected is None or actual_profit is None:
            return None
        
        actual = actual_profit
        
        if actual < 0:
            return "LOSS"
        if actual >= expected * 1.1:
            return "OUTPERFORMED"
        if actual >= expected * 0.9:
            return "MET_EXPECTATION"
        return "UNDERPERFORMED"


    # ══════════════════════════════════════════════════════════════
    # Data Gathering
    # ══════════════════════════════════════════════════════════════

    async def _get_trip_expenses(self, trip: Trip) -> Sequence[Expense]:
        try:
            expenses = await self.uow.repositories.expense.get_expenses_by_trip(trip.id)
            return [e for e in expenses if e.status != ExpenseStatus.REJECTED]
        except Exception:
            logger.warning(f"Failed to load expenses for trip {trip.id}")
            return []

    async def _get_historical_trip_costs(self, trips: List[Trip]) -> dict[int, float]:
        """Load actual historical expenses for trips, falling back to planned_cost."""
        costs: dict[int, float] = {}
        for t in trips:
            actual = await self._get_historical_expenses_for_trip(t.id)
            if actual and actual > 0:
                costs[t.id] = round(actual, 2)
            elif t.planned_cost and t.planned_cost > 0:
                costs[t.id] = round(t.planned_cost, 2)
        return costs

    async def _get_trip_fuel_transactions(self, trip: Trip) -> Sequence[FuelTransaction]:
        """Get fuel transactions for the trip's vehicle during the trip time window."""
        if not trip.vehicle_id:
            return []
        try:
            all_txns = await self.uow.repositories.fuel.get_fuel_transactions_by_truck(
                trip.vehicle_id, limit=500
            )
            # Filter to trip time window
            start = trip.actual_start_time or trip.planned_start_time
            end = trip.actual_end_time or trip.planned_end_time
            if not start:
                return all_txns[:20]  # No time filter available, return recent

            filtered = []
            for txn in all_txns:
                txn_time = txn.timestamp
                # Make both naive for comparison if needed
                if start and txn_time:
                    s = start.replace(tzinfo=None) if start.tzinfo else start
                    t = txn_time.replace(tzinfo=None) if txn_time.tzinfo else txn_time
                    e = end.replace(tzinfo=None) if end and end.tzinfo else (end if end else None)
                    if t >= s and (e is None or t <= e):
                        filtered.append(txn)
            return filtered
        except Exception:
            logger.warning(f"Failed to load fuel transactions for trip {trip.id}")
            return []

    async def _get_historical_trips_by_vehicle(self, trip: Trip) -> List[Trip]:
        if not trip.vehicle_id:
            return []
        try:
            trips = await self.uow.repositories.trip.get_trips_by_vehicle(
                trip.vehicle_id, limit=20
            )
            return [t for t in trips if t.id != trip.id and t.status == TripStatus.COMPLETED]
        except Exception:
            return []

    async def _get_historical_trips_by_driver(self, trip: Trip) -> List[Trip]:
        if not trip.driver_id:
            return []
        try:
            trips = await self.uow.repositories.trip.get_trips_by_driver(
                trip.driver_id, limit=20
            )
            return [t for t in trips if t.id != trip.id and t.status == TripStatus.COMPLETED]
        except Exception:
            return []

    async def _get_trip_fuel_telemetry(self, trip: Trip) -> dict:
        """Analyze FuelLog sensor readings for theft alerts and stationary engine idling."""
        empty = {"log_count": 0, "theft_alerts": 0, "theft_liters": 0.0, "idle_hours": 0.0, "idle_liters": 0.0}
        session = self._get_db_session()
        if session is None or not trip.vehicle_id or not trip.actual_start_time:
            return empty
        try:
            from datetime import timezone, timedelta
            from sqlalchemy import select, asc
            from models.fuel_log import FuelLog

            end_ts = trip.actual_end_time or datetime.now(timezone.utc)
            stmt = (
                select(FuelLog)
                .where(
                    FuelLog.vehicle_id == trip.vehicle_id,
                    FuelLog.timestamp >= trip.actual_start_time,
                    FuelLog.timestamp <= end_ts,
                )
                .order_by(asc(FuelLog.timestamp))
            )
            logs = list((await session.execute(stmt)).scalars().all())
            if not logs:
                return empty

            theft_alerts = 0
            theft_liters = 0.0
            idle_seconds = 0.0
            for idx, log in enumerate(logs):
                if getattr(log, "is_theft_alert", False):
                    theft_alerts += 1
                    drop = 0.0
                    if idx > 0 and logs[idx - 1].filtered_level > log.filtered_level:
                        drop = logs[idx - 1].filtered_level - log.filtered_level
                    elif log.expected_level and log.expected_level > log.filtered_level:
                        drop = log.expected_level - log.filtered_level
                    theft_liters += max(0.0, drop)
                if idx > 0 and log.speed <= 2.0 and logs[idx - 1].speed <= 2.0:
                    dt = (log.timestamp - logs[idx - 1].timestamp).total_seconds()
                    if 60 <= dt <= 7200:
                        idle_seconds += dt

            idle_hours = round(idle_seconds / 3600.0, 2)
            idle_liters = round(idle_hours * 2.5, 1)  # ~2.5 L/hr commercial diesel idle burn
            return {
                "log_count": len(logs),
                "theft_alerts": theft_alerts,
                "theft_liters": round(theft_liters, 1),
                "idle_hours": idle_hours,
                "idle_liters": idle_liters,
            }
        except Exception as e:
            logger.debug(f"Could not analyze fuel sensor telemetry for trip {trip.id}: {e}")
            return empty

    async def _get_installed_tyre_wear_estimate(self, trip: Trip) -> dict:
        """Estimate amortized tyre wear cost across tyres currently installed on the vehicle."""
        empty = {"tyre_count": 0, "wear_cost": 0.0, "cost_per_km": 0.0}
        session = self._get_db_session()
        eff_dist = trip.actual_distance or trip.planned_distance or trip.route_distance_km
        if session is None or not trip.vehicle_id or not eff_dist or eff_dist <= 0:
            return empty
        try:
            from sqlalchemy import select
            from models.tyre_domain import Tyre, TyreStatus

            stmt = select(Tyre).where(
                Tyre.company_id == trip.company_id,
                Tyre.current_vehicle_id == trip.vehicle_id,
                Tyre.current_status == TyreStatus.INSTALLED,
            )
            tyres = list((await session.execute(stmt)).scalars().all())
            if not tyres:
                return empty

            cost_per_km = 0.0
            for t in tyres:
                if t.purchase_cost and t.purchase_cost > 0:
                    cost_per_km += float(t.purchase_cost) / 80000.0
            if cost_per_km <= 0:
                return {"tyre_count": len(tyres), "wear_cost": 0.0, "cost_per_km": 0.0}

            wear_cost = round(cost_per_km * eff_dist, 2)
            return {
                "tyre_count": len(tyres),
                "wear_cost": wear_cost,
                "cost_per_km": round(cost_per_km, 2),
            }
        except Exception as e:
            logger.debug(f"Could not compute tyre wear estimate for trip {trip.id}: {e}")
            return empty

    async def _check_post_trip_backhaul(self, trip: Trip) -> bool:
        """Check if vehicle started a follow-on trip near destination within 48h of completion."""
        session = self._get_db_session()
        if (
            session is None
            or trip.status != TripStatus.COMPLETED
            or not trip.vehicle_id
            or not trip.actual_end_time
            or trip.destination_lat is None
            or trip.destination_lng is None
        ):
            return True
        try:
            from datetime import timedelta, timezone
            from sqlalchemy import select
            from services.deviation_service import haversine_distance

            end_t = trip.actual_end_time
            if end_t.tzinfo is None:
                end_t = end_t.replace(tzinfo=timezone.utc)
            stmt = select(Trip).where(
                Trip.vehicle_id == trip.vehicle_id,
                Trip.id != trip.id,
                Trip.status.in_([TripStatus.CREATED, TripStatus.IN_PROGRESS, TripStatus.COMPLETED]),
                Trip.origin_lat.isnot(None),
                Trip.origin_lng.isnot(None),
            )
            candidates = (await session.execute(stmt)).scalars().all()
            for c in candidates:
                c_start = c.actual_start_time or c.planned_start_time
                if not c_start:
                    continue
                if c_start.tzinfo is None:
                    c_start = c_start.replace(tzinfo=timezone.utc)
                if end_t - timedelta(hours=2) <= c_start <= end_t + timedelta(hours=48):
                    if haversine_distance(trip.destination_lat, trip.destination_lng, c.origin_lat, c.origin_lng) <= 50000.0:
                        return True
            return False
        except Exception:
            return True

    async def _get_trip_route_deviations(self, trip: Trip) -> list:
        """Load non-dismissed corridor deviation events for the trip when DB session is available."""
        session = self._get_db_session()
        if session is None:
            return []
        try:
            from sqlalchemy import select
            from models.route_domain import RouteDeviationEvent, DeviationStatus
            stmt = select(RouteDeviationEvent).where(
                RouteDeviationEvent.trip_id == trip.id,
                RouteDeviationEvent.status != DeviationStatus.DISMISSED,
            )
            res = await session.execute(stmt)
            return list(res.scalars().all())
        except Exception as e:
            logger.debug(f"Could not query route deviations for trip {trip.id}: {e}")
            return []

    @staticmethod
    def _get_planned_distance(trip: Trip) -> Optional[float]:
        snapshot = trip.intelligence_snapshot or {}
        return trip.planned_distance or trip.route_distance_km or snapshot.get("expected_distance")

    @staticmethod
    def _get_planned_cost(trip: Trip) -> Optional[float]:
        snapshot = trip.intelligence_snapshot or {}
        return trip.planned_cost or trip.expected_cost or snapshot.get("expected_total_cost")

    @staticmethod
    def _get_planned_fuel(trip: Trip) -> Optional[float]:
        snapshot = trip.intelligence_snapshot or {}
        return trip.planned_fuel_liters or snapshot.get("expected_fuel_liters")

    def _get_planned_duration(self, trip: Trip) -> Optional[float]:
        explicit = self._calc_duration_hours(trip.planned_start_time, trip.planned_end_time)
        if explicit is not None and explicit > 0:
            return explicit
        snapshot = trip.intelligence_snapshot or {}
        return trip.route_duration_hours or snapshot.get("expected_duration_hours")

    def _filter_same_route_trips(self, trips: List[Trip], current: Trip) -> List[Trip]:
        """Filter trips on the same corridor via geospatial radius (25 km), falling back to string match."""
        from services.deviation_service import haversine_distance

        has_coords = (
            current.origin_lat is not None and current.origin_lng is not None
            and current.destination_lat is not None and current.destination_lng is not None
        )
        origin = current.origin_location.strip().lower() if current.origin_location else None
        dest = current.destination_location.strip().lower() if current.destination_location else None

        if not has_coords and (not origin or not dest):
            return []

        seen_ids = set()
        result = []
        for t in trips:
            if t.id in seen_ids or t.id == current.id:
                continue
            seen_ids.add(t.id)

            if (
                has_coords
                and t.origin_lat is not None and t.origin_lng is not None
                and t.destination_lat is not None and t.destination_lng is not None
            ):
                orig_dist = haversine_distance(current.origin_lat, current.origin_lng, t.origin_lat, t.origin_lng)
                dest_dist = haversine_distance(current.destination_lat, current.destination_lng, t.destination_lat, t.destination_lng)
                if orig_dist <= 25000.0 and dest_dist <= 25000.0:
                    result.append(t)
                    continue

            if (
                origin and dest and t.origin_location and t.destination_location
                and t.origin_location.strip().lower() == origin
                and t.destination_location.strip().lower() == dest
            ):
                result.append(t)
        return result

    # ══════════════════════════════════════════════════════════════
    # Section 1: Financial Summary
    # ══════════════════════════════════════════════════════════════

    def _compute_financial_summary(
        self, trip: Trip, expenses: Sequence[Expense]
    ) -> FinancialSummary:
        revenue = trip.revenue
        total_cost = sum(e.amount for e in expenses) if expenses else None
        distance = trip.actual_distance

        net_profit = None
        profit_margin_pct = None
        cost_per_km = None
        revenue_per_km = None
        has_data = False

        if revenue is not None and total_cost is not None:
            net_profit = revenue - total_cost
            has_data = True
            if revenue > 0:
                profit_margin_pct = round((net_profit / revenue) * 100, 1)

        if total_cost is not None and distance and distance > 0:
            cost_per_km = round(total_cost / distance, 2)

        if revenue is not None and distance and distance > 0:
            revenue_per_km = round(revenue / distance, 2)

        if revenue is not None or total_cost is not None:
            has_data = True

        return FinancialSummary(
            revenue=revenue,
            total_cost=round(total_cost, 2) if total_cost is not None else None,
            net_profit=round(net_profit, 2) if net_profit is not None else None,
            profit_margin_pct=profit_margin_pct,
            cost_per_km=cost_per_km,
            revenue_per_km=revenue_per_km,
            has_sufficient_data=has_data,
        )

    # ══════════════════════════════════════════════════════════════
    # Section 2: Cost Breakdown
    # ══════════════════════════════════════════════════════════════

    def _compute_cost_breakdown(
        self, expenses: Sequence[Expense], revenue: Optional[float]
    ) -> List[CostBreakdownItem]:
        if not expenses:
            return []

        category_totals: dict[str, float] = {}
        for e in expenses:
            cat = e.category.value if e.category else "MISCELLANEOUS"
            category_totals[cat] = category_totals.get(cat, 0) + e.amount

        total_cost = sum(category_totals.values())
        if total_cost <= 0:
            return []

        items = []
        for cat, amount in sorted(category_totals.items(), key=lambda x: -x[1]):
            items.append(CostBreakdownItem(
                category=cat,
                category_label=CATEGORY_LABELS.get(cat, cat.replace("_", " ").title()),
                amount=round(amount, 2),
                percentage=round((amount / total_cost) * 100, 1),
            ))
        return items

    # ══════════════════════════════════════════════════════════════
    # Section 3: Planned vs Actual
    # ══════════════════════════════════════════════════════════════

    def _compute_planned_vs_actual(
        self, trip: Trip, expenses: Sequence[Expense],
        fuel_transactions: Sequence[FuelTransaction]
    ) -> List[PlannedVsActualItem]:
        items = []
        planned_distance = self._get_planned_distance(trip)
        planned_duration = self._get_planned_duration(trip)
        planned_fuel = self._get_planned_fuel(trip)
        planned_cost = self._get_planned_cost(trip)

        # Distance
        if planned_distance is not None or trip.actual_distance is not None:
            variance, variance_pct, severity = self._calc_variance(
                planned_distance, trip.actual_distance, DISTANCE_VARIANCE_WARNING_PCT
            )
            items.append(PlannedVsActualItem(
                metric="distance", metric_label="Distance",
                planned=round(planned_distance, 1) if planned_distance is not None else None,
                actual=round(trip.actual_distance, 1) if trip.actual_distance is not None else None,
                variance=round(variance, 1) if variance is not None else None,
                variance_pct=variance_pct,
                unit="km", severity=severity,
                has_data=planned_distance is not None and trip.actual_distance is not None,
            ))

        # Duration (hours)
        actual_duration = self._calc_duration_hours(trip.actual_start_time, trip.actual_end_time)
        if planned_duration is not None or actual_duration is not None:
            variance, variance_pct, severity = self._calc_variance(
                planned_duration, actual_duration, DURATION_VARIANCE_WARNING_PCT,
                critical_pct=DURATION_VARIANCE_CRITICAL_PCT,
            )
            items.append(PlannedVsActualItem(
                metric="duration", metric_label="Duration",
                planned=round(planned_duration, 1) if planned_duration else None,
                actual=round(actual_duration, 1) if actual_duration else None,
                variance=round(variance, 1) if variance is not None else None,
                variance_pct=variance_pct,
                unit="hours", severity=severity,
                has_data=planned_duration is not None and actual_duration is not None,
            ))

        # Fuel (liters)
        actual_fuel = trip.actual_fuel_liters
        if planned_fuel is not None or actual_fuel is not None:
            variance, variance_pct, severity = self._calc_variance(
                planned_fuel, actual_fuel,
                FUEL_VARIANCE_WARNING_PCT, FUEL_VARIANCE_CRITICAL_PCT,
            )
            items.append(PlannedVsActualItem(
                metric="fuel", metric_label="Fuel Consumption",
                planned=round(planned_fuel, 1) if planned_fuel is not None else None,
                actual=round(actual_fuel, 1) if actual_fuel is not None else None,
                variance=round(variance, 1) if variance is not None else None,
                variance_pct=variance_pct,
                unit="liters", severity=severity,
                has_data=planned_fuel is not None and actual_fuel is not None,
            ))

        # Cost
        total_cost = sum(e.amount for e in expenses) if expenses else None
        if planned_cost is not None or total_cost is not None:
            variance, variance_pct, severity = self._calc_variance(
                planned_cost, total_cost, COST_VARIANCE_WARNING_PCT,
            )
            items.append(PlannedVsActualItem(
                metric="cost", metric_label="Total Cost",
                planned=round(planned_cost, 2) if planned_cost is not None else None,
                actual=round(total_cost, 2) if total_cost is not None else None,
                variance=round(variance, 2) if variance is not None else None,
                variance_pct=variance_pct,
                unit="₹", severity=severity,
                has_data=planned_cost is not None and total_cost is not None,
            ))

        # Revenue
        if trip.revenue is not None:
            items.append(PlannedVsActualItem(
                metric="revenue", metric_label="Revenue",
                planned=trip.revenue, actual=trip.revenue,
                variance=0, variance_pct=0,
                unit="₹", severity=InsightSeverity.INFO,
                has_data=True,
            ))

        return items

    # ══════════════════════════════════════════════════════════════
    # Section 4: Insights / Root-Cause Analysis
    # ══════════════════════════════════════════════════════════════

    def _generate_insights(
        self, trip: Trip, expenses: Sequence[Expense],
        fuel_transactions: Sequence[FuelTransaction],
        historical_trips: List[Trip],
        hist_costs: Optional[dict[int, float]] = None,
        route_deviations: Optional[list] = None,
        fuel_telemetry: Optional[dict] = None,
        has_backhaul: Optional[bool] = None,
        cfg=None,
    ) -> List[Insight]:
        from services.trip_intelligence_config import intelligence_config
        active_cfg = cfg or intelligence_config
        fuel_warn = active_cfg.fuel_variance_warning_pct
        fuel_crit = active_cfg.fuel_variance_critical_pct
        dur_warn = active_cfg.duration_variance_warning_pct
        dur_crit = active_cfg.duration_variance_critical_pct
        dist_warn = active_cfg.distance_variance_warning_pct
        cost_warn = active_cfg.cost_variance_warning_pct

        insights = []
        planned_fuel = self._get_planned_fuel(trip)
        planned_duration = self._get_planned_duration(trip)
        planned_distance = self._get_planned_distance(trip)
        planned_cost = self._get_planned_cost(trip)

        # ── Fuel anomaly + root cause attribution ──
        actual_fuel = trip.actual_fuel_liters
        ft = fuel_telemetry or {}
        if planned_fuel and actual_fuel:
            variance_pct = ((actual_fuel - planned_fuel) / planned_fuel) * 100
            if variance_pct > fuel_warn:
                severity = (InsightSeverity.CRITICAL if variance_pct > fuel_crit
                            else InsightSeverity.WARNING)
                ev_list = [
                    EvidenceRef(evidence_type="fuel_transactions",
                                label="Fuel transaction records",
                                detail=f"{len(fuel_transactions)} transactions during trip"),
                    EvidenceRef(evidence_type="trip_record",
                                label="Planned fuel baseline",
                                detail=f"{planned_fuel:.0f}L planned"),
                ]
                if ft.get("idle_liters", 0) > 0:
                    ev_list.append(EvidenceRef(
                        evidence_type="fuel_sensor_logs",
                        label="Estimated idle burn",
                        detail=f"~{ft['idle_liters']}L across {ft.get('idle_hours', 0)}h stationary",
                    ))
                if ft.get("theft_liters", 0) > 0:
                    ev_list.append(EvidenceRef(
                        evidence_type="fuel_sensor_logs",
                        label="Sensor theft drop",
                        detail=f"~{ft['theft_liters']}L across {ft.get('theft_alerts', 0)} alert(s)",
                    ))
                insights.append(Insight(
                    insight_type=InsightType.FUEL_ANOMALY,
                    severity=severity,
                    title="Above-expected fuel consumption",
                    description=(
                        f"Fuel consumption was {variance_pct:.1f}% higher than the planned "
                        f"baseline ({planned_fuel:.0f}L planned vs "
                        f"{actual_fuel:.0f}L actual)."
                    ),
                    impact_amount=self._estimate_fuel_cost_impact(
                        actual_fuel - planned_fuel, expenses, fuel_transactions
                    ),
                    is_estimate=True,
                    evidence=ev_list,
                ))

        # ── Fuel Theft / Receipt Discrepancy Root Cause ──
        receipt_shortfall = sum(
            abs(float(t.variance_liters))
            for t in fuel_transactions
            if getattr(t, "variance_liters", None) is not None and t.variance_liters < -5.0
        )
        theft_liters = float(ft.get("theft_liters", 0.0) or 0.0)
        theft_alerts = int(ft.get("theft_alerts", 0) or 0)
        if theft_alerts > 0 or receipt_shortfall > 0:
            total_unexplained_l = round(theft_liters + receipt_shortfall, 1)
            impact = self._estimate_fuel_cost_impact(
                max(total_unexplained_l, 10.0), expenses, fuel_transactions
            )
            details = []
            if theft_alerts > 0:
                details.append(f"{theft_alerts} static tank drop alert(s) (~{theft_liters:.1f}L)")
            if receipt_shortfall > 0:
                details.append(f"{receipt_shortfall:.1f}L pump receipt vs sensor shortfall")
            insights.append(Insight(
                insight_type=InsightType.FUEL_THEFT,
                severity=InsightSeverity.CRITICAL,
                title="Fuel theft or receipt discrepancy detected",
                description=f"Suspected fuel loss from {' and '.join(details)}.",
                impact_amount=impact,
                is_estimate=True,
                evidence=[
                    EvidenceRef(
                        evidence_type="fuel_sensor_logs",
                        label="Fuel loss signals",
                        detail="; ".join(details),
                    )
                ],
            ))

        # ── Excessive Idling Root Cause ──
        idle_hours = float(ft.get("idle_hours", 0.0) or 0.0)
        idle_liters = float(ft.get("idle_liters", 0.0) or 0.0)
        if idle_hours >= 1.5 and idle_liters > 0:
            idle_impact = self._estimate_fuel_cost_impact(idle_liters, expenses, fuel_transactions)
            insights.append(Insight(
                insight_type=InsightType.EXCESSIVE_IDLING,
                severity=InsightSeverity.WARNING,
                title="Excessive engine idling burned extra fuel",
                description=(
                    f"Vehicle idled stationary for ~{idle_hours:.1f} hours during the trip, "
                    f"consuming an estimated {idle_liters:.1f}L of diesel."
                ),
                impact_amount=idle_impact,
                is_estimate=True,
                evidence=[
                    EvidenceRef(
                        evidence_type="fuel_sensor_logs",
                        label="Zero-speed telemetry intervals",
                        detail=f"{idle_hours:.1f}h stationary (~{idle_liters:.1f}L burn)",
                    )
                ],
            ))

        # ── Duration / delay anomaly ──
        actual_duration = self._calc_duration_hours(trip.actual_start_time, trip.actual_end_time)
        if planned_duration and actual_duration:
            duration_variance_pct = ((actual_duration - planned_duration) / planned_duration) * 100
            if duration_variance_pct > dur_warn:
                excess_hours = actual_duration - planned_duration
                severity = (InsightSeverity.CRITICAL if duration_variance_pct > dur_crit
                            else InsightSeverity.WARNING)
                insights.append(Insight(
                    insight_type=InsightType.DURATION_ANOMALY,
                    severity=severity,
                    title="Trip exceeded expected duration",
                    description=(
                        f"The trip exceeded the expected duration by {duration_variance_pct:.0f}% "
                        f"({excess_hours:.1f} additional hours). "
                        f"Planned: {planned_duration:.1f}h, Actual: {actual_duration:.1f}h."
                    ),
                    evidence=[
                        EvidenceRef(evidence_type="trip_timeline",
                                    label="Trip start/end timestamps",
                                    detail=f"Actual duration: {actual_duration:.1f}h"),
                    ],
                ))

        # ── Distance / Corridor deviation ──
        dist_flagged = False
        if planned_distance and trip.actual_distance:
            dist_variance = trip.actual_distance - planned_distance
            dist_variance_pct = (dist_variance / planned_distance) * 100
            if dist_variance_pct > dist_warn:
                dist_flagged = True
                insights.append(Insight(
                    insight_type=InsightType.DISTANCE_ANOMALY,
                    severity=InsightSeverity.WARNING,
                    title="Route deviation detected",
                    description=(
                        f"The vehicle travelled {dist_variance:.0f} km above the planned route "
                        f"({planned_distance:.0f} km planned vs {trip.actual_distance:.0f} km actual)."
                    ),
                    evidence=[
                        EvidenceRef(evidence_type="trip_record",
                                    label="Planned vs actual distance",
                                    detail=f"+{dist_variance:.0f} km deviation"),
                    ],
                ))

        if route_deviations and not dist_flagged:
            confirmed_devs = [
                rd for rd in route_deviations
                if getattr(getattr(rd, "status", None), "value", str(getattr(rd, "status", "")))
                in ("CONFIRMED", "SUSPECTED", "OBSTRUCTION_REPORTED", "RESOLVED", "APPROVED_DETOUR")
            ]
            if confirmed_devs:
                max_m = max((getattr(rd, "max_distance_meters", 0.0) or 0.0) for rd in confirmed_devs)
                has_crit = any(getattr(getattr(rd, "severity", None), "value", "") == "CRITICAL" for rd in confirmed_devs)
                insights.append(Insight(
                    insight_type=InsightType.DISTANCE_ANOMALY,
                    severity=InsightSeverity.CRITICAL if has_crit else InsightSeverity.WARNING,
                    title="Corridor deviation events recorded",
                    description=(
                        f"{len(confirmed_devs)} route deviation incident(s) detected during transit "
                        f"(peak offset {max_m:.0f}m from approved route)."
                    ),
                    evidence=[
                        EvidenceRef(
                            evidence_type="route_deviations",
                            label="GPS corridor alerts",
                            detail=f"{len(confirmed_devs)} event(s), peak {max_m:.0f}m",
                        )
                    ],
                ))

        # ── Detention (check for detention expenses) ──
        detention_expenses = [e for e in expenses if e.category and e.category.value == "DETENTION"]
        if detention_expenses:
            detention_total = sum(e.amount for e in detention_expenses)
            insights.append(Insight(
                insight_type=InsightType.DETENTION,
                severity=InsightSeverity.WARNING,
                title="Detention charges incurred",
                description=(
                    f"₹{detention_total:,.0f} in detention charges were recorded for this trip "
                    f"across {len(detention_expenses)} expense entry(ies)."
                ),
                impact_amount=detention_total,
                is_estimate=False,
                evidence=[
                    EvidenceRef(evidence_type="expense_records",
                                label="Detention expense entries",
                                detail=f"{len(detention_expenses)} records totalling ₹{detention_total:,.0f}"),
                ],
            ))

        # ── Expense anomaly (distance-normalized ₹/km when distances available, else total ₹) ──
        if expenses and historical_trips:
            current_cost = sum(e.amount for e in expenses)
            curr_dist = trip.actual_distance or planned_distance
            hist_cpk = []
            if curr_dist and curr_dist > 0:
                for ht in historical_trips:
                    hc = self._estimate_trip_cost(ht, hist_costs)
                    hd = ht.actual_distance or ht.planned_distance or ht.route_distance_km
                    if hc and hc > 0 and hd and hd > 0:
                        hist_cpk.append(hc / hd)

            if hist_cpk:
                avg_cpk = sum(hist_cpk) / len(hist_cpk)
                curr_cpk = current_cost / curr_dist
                cpk_var_pct = ((curr_cpk - avg_cpk) / avg_cpk) * 100 if avg_cpk > 0 else 0
                if cpk_var_pct > EXPENSE_VARIANCE_WARNING_PCT:
                    expected_at_dist = avg_cpk * curr_dist
                    insights.append(Insight(
                        insight_type=InsightType.EXPENSE_ANOMALY,
                        severity=InsightSeverity.WARNING,
                        title="Cost per km above vehicle history",
                        description=(
                            f"Trip cost per km was {cpk_var_pct:.0f}% higher than this vehicle's "
                            f"historical average (₹{curr_cpk:.1f}/km vs avg ₹{avg_cpk:.1f}/km)."
                        ),
                        impact_amount=round(current_cost - expected_at_dist, 2),
                        is_estimate=True,
                        evidence=[
                            EvidenceRef(evidence_type="expense_records",
                                        label="Current cost / km",
                                        detail=f"₹{curr_cpk:.1f}/km (₹{current_cost:,.0f} over {curr_dist:.0f} km)"),
                            EvidenceRef(evidence_type="historical_data",
                                        label="Historical vehicle avg",
                                        detail=f"₹{avg_cpk:.1f}/km across {len(hist_cpk)} trips"),
                        ],
                    ))
            else:
                avg_historical_cost = self._calc_avg_trip_cost_from_history(historical_trips, hist_costs)
                if avg_historical_cost and avg_historical_cost > 0:
                    expense_variance_pct = ((current_cost - avg_historical_cost) / avg_historical_cost) * 100
                    if expense_variance_pct > EXPENSE_VARIANCE_WARNING_PCT:
                        insights.append(Insight(
                            insight_type=InsightType.EXPENSE_ANOMALY,
                            severity=InsightSeverity.WARNING,
                            title="Expenses above historical average",
                            description=(
                                f"Total expenses were {expense_variance_pct:.0f}% higher than the "
                                f"historical average for similar trips (₹{current_cost:,.0f} vs "
                                f"avg ₹{avg_historical_cost:,.0f})."
                            ),
                            impact_amount=round(current_cost - avg_historical_cost, 2),
                            is_estimate=True,
                            evidence=[
                                EvidenceRef(evidence_type="expense_records",
                                            label="Current trip expenses",
                                            detail=f"₹{current_cost:,.0f} total"),
                                EvidenceRef(evidence_type="historical_data",
                                            label="Historical average",
                                            detail=f"₹{avg_historical_cost:,.0f} across {len(historical_trips)} trips"),
                            ],
                        ))

        # ── Cost overrun ──
        if planned_cost and expenses:
            total_cost = sum(e.amount for e in expenses)
            cost_overrun = total_cost - planned_cost
            cost_overrun_pct = (cost_overrun / planned_cost) * 100
            if cost_overrun_pct > cost_warn:
                insights.append(Insight(
                    insight_type=InsightType.COST_OVERRUN,
                    severity=InsightSeverity.WARNING,
                    title="Cost exceeded budget",
                    description=(
                        f"Actual cost exceeded the planned budget by {cost_overrun_pct:.0f}% "
                        f"(₹{cost_overrun:,.0f} overrun)."
                    ),
                    impact_amount=round(cost_overrun, 2),
                    is_estimate=False,
                    evidence=[
                        EvidenceRef(evidence_type="trip_record",
                                    label="Planned cost",
                                    detail=f"₹{planned_cost:,.0f}"),
                        EvidenceRef(evidence_type="expense_records",
                                    label="Actual cost",
                                    detail=f"₹{total_cost:,.0f}"),
                    ],
                ))

        # ── Empty Return / Unpaired Backhaul ──
        eff_dist = trip.actual_distance or planned_distance
        if has_backhaul is False and eff_dist and eff_dist >= 150.0:
            est_reposition_fuel = (eff_dist / max(active_cfg.default_fuel_efficiency_kmpl, 1.0)) * active_cfg.default_fuel_price_per_liter
            est_empty_cost = round(est_reposition_fuel * 0.9, 2)
            insights.append(Insight(
                insight_type=InsightType.EMPTY_RETURN,
                severity=InsightSeverity.INFO,
                title="No return load paired at destination",
                description=(
                    f"No follow-on load was scheduled within 48 hours near {trip.destination_location or 'destination'}. "
                    f"An empty deadhead return adds ~₹{est_empty_cost:,.0f} in repositioning fuel."
                ),
                impact_amount=None,
                is_estimate=True,
                evidence=[
                    EvidenceRef(
                        evidence_type="trip_history",
                        label="Post-trip vehicle schedule",
                        detail="0 follow-on trips found within 50km over 48h",
                    )
                ],
            ))

        return insights

    # ══════════════════════════════════════════════════════════════
    # Section 5: Profit Loss Contributors
    # ══════════════════════════════════════════════════════════════

    def _compute_profit_loss_contributors(
        self, trip: Trip, expenses: Sequence[Expense], insights: List[Insight],
        tyre_wear: Optional[dict] = None,
    ) -> List[ProfitLossContributor]:
        """Rank the biggest contributors to profit loss using insights."""
        contributors = []
        for insight in insights:
            if insight.impact_amount and insight.impact_amount > 0:
                contributors.append(ProfitLossContributor(
                    rank=0,
                    title=insight.title,
                    description=insight.description,
                    impact_amount=round(insight.impact_amount, 2),
                    is_estimate=insight.is_estimate,
                    severity=insight.severity,
                    evidence_refs=[e.label for e in insight.evidence],
                ))

        tw = tyre_wear or {}
        if tw.get("wear_cost", 0) > 0:
            contributors.append(ProfitLossContributor(
                rank=0,
                title="Estimated Tyre Wear Depreciation",
                description=(
                    f"Amortized tread wear across {tw['tyre_count']} installed tyre(s) "
                    f"at ~₹{tw['cost_per_km']:.2f}/km."
                ),
                impact_amount=tw["wear_cost"],
                is_estimate=True,
                severity=InsightSeverity.INFO,
                evidence_refs=["tyre_lifecycle"],
            ))

        # Sort by impact descending, assign ranks
        contributors.sort(key=lambda c: c.impact_amount or 0, reverse=True)
        for i, c in enumerate(contributors):
            c.rank = i + 1

        return contributors

    # ══════════════════════════════════════════════════════════════
    # Section 6: Trip Efficiency Score
    # ══════════════════════════════════════════════════════════════

    def _compute_efficiency_score(
        self, trip: Trip, expenses: Sequence[Expense],
        fuel_transactions: Sequence[FuelTransaction],
        financial_summary: FinancialSummary,
        route_deviations: Optional[list] = None,
    ) -> TripEfficiencyScore:
        sub_scores = []
        weighted_scores: List[tuple[float, float]] = []

        weights = {
            "profitability": 0.30,
            "cost_efficiency": 0.25,
            "fuel_efficiency": 0.20,
            "time_efficiency": 0.15,
            "route_efficiency": 0.10,
        }

        # Fuel efficiency (100 = on target, penalty for excess)
        fuel_score = self._score_fuel_efficiency(trip)
        sub_scores.append(EfficiencySubScore(
            name="fuel_efficiency", label="Fuel Efficiency",
            score=fuel_score, has_data=fuel_score is not None,
        ))
        if fuel_score is not None:
            weighted_scores.append((fuel_score, weights["fuel_efficiency"]))

        # Cost efficiency (100 = at or below planned cost)
        cost_score = self._score_cost_efficiency(trip, expenses)
        sub_scores.append(EfficiencySubScore(
            name="cost_efficiency", label="Cost Efficiency",
            score=cost_score, has_data=cost_score is not None,
        ))
        if cost_score is not None:
            weighted_scores.append((cost_score, weights["cost_efficiency"]))

        # Time efficiency (100 = on time)
        time_score = self._score_time_efficiency(trip)
        sub_scores.append(EfficiencySubScore(
            name="time_efficiency", label="Time Efficiency",
            score=time_score, has_data=time_score is not None,
        ))
        if time_score is not None:
            weighted_scores.append((time_score, weights["time_efficiency"]))

        # Route efficiency (100 = no deviation)
        route_score = self._score_route_efficiency(trip, route_deviations)
        sub_scores.append(EfficiencySubScore(
            name="route_efficiency", label="Route Efficiency",
            score=route_score, has_data=route_score is not None,
        ))
        if route_score is not None:
            weighted_scores.append((route_score, weights["route_efficiency"]))

        # Profitability (100 = high margin)
        profit_score = self._score_profitability(financial_summary)
        sub_scores.append(EfficiencySubScore(
            name="profitability", label="Profitability",
            score=profit_score, has_data=profit_score is not None,
        ))
        if profit_score is not None:
            weighted_scores.append((profit_score, weights["profitability"]))

        # Overall weighted score
        if len(weighted_scores) >= 2:
            total_w = sum(w for _, w in weighted_scores)
            overall = round(sum(s * w for s, w in weighted_scores) / total_w, 0)
            grade = self._score_to_grade(overall)
            explanation = self._build_score_explanation(overall, grade, sub_scores)
            data_quality = DataQuality.HIGH if len(weighted_scores) >= 4 else DataQuality.MEDIUM
            return TripEfficiencyScore(
                overall_score=overall,
                grade=grade,
                explanation=explanation,
                sub_scores=sub_scores,
                data_quality=data_quality,
                has_sufficient_data=True,
            )
        else:
            return TripEfficiencyScore(
                overall_score=None,
                grade=None,
                explanation="Score unavailable — insufficient trip data to compute a reliable efficiency score.",
                sub_scores=sub_scores,
                data_quality=DataQuality.INSUFFICIENT,
                has_sufficient_data=False,
            )

    def _score_fuel_efficiency(self, trip: Trip) -> Optional[float]:
        planned_fuel = self._get_planned_fuel(trip)
        if not planned_fuel or not trip.actual_fuel_liters:
            return None
        actual = trip.actual_fuel_liters
        if actual <= 0:
            return None
        ratio = actual / planned_fuel
        # 1.0 = 100, 1.15 = 70, 1.30+ = 40
        score = max(0, min(100, 100 - (ratio - 1.0) * 200))
        return round(score)

    def _score_cost_efficiency(self, trip: Trip, expenses: Sequence[Expense]) -> Optional[float]:
        planned_cost = self._get_planned_cost(trip)
        if not planned_cost or not expenses:
            return None
        actual = sum(e.amount for e in expenses)
        if actual <= 0:
            return None
        ratio = actual / planned_cost
        score = max(0, min(100, 100 - (ratio - 1.0) * 200))
        return round(score)

    def _score_time_efficiency(self, trip: Trip) -> Optional[float]:
        planned = self._get_planned_duration(trip)
        actual = self._calc_duration_hours(trip.actual_start_time, trip.actual_end_time)
        if not planned or not actual:
            return None
        ratio = actual / planned
        score = max(0, min(100, 100 - (ratio - 1.0) * 150))
        return round(score)

    def _score_route_efficiency(self, trip: Trip, route_deviations: Optional[list] = None) -> Optional[float]:
        planned_dist = self._get_planned_distance(trip)
        if not planned_dist or not trip.actual_distance:
            return None
        ratio = trip.actual_distance / planned_dist
        score = max(0, min(100, 100 - (ratio - 1.0) * 300))
        if route_deviations:
            penalty = min(30, len(route_deviations) * 10)
            score = max(0, score - penalty)
        return round(score)

    def _score_profitability(self, summary: FinancialSummary) -> Optional[float]:
        if summary.profit_margin_pct is None:
            return None
        margin = summary.profit_margin_pct
        # Commercial freight realistic benchmarks:
        # >= 20% margin is outstanding (100)
        # 10% to 20% margin is healthy (75 to 100)
        # 0% to 10% margin is break-even to modest (40 to 75)
        # Negative margin scales down from 40 to 0
        if margin >= 20.0:
            return 100
        elif margin >= 10.0:
            return round(75 + ((margin - 10.0) / 10.0) * 25)
        elif margin >= 0:
            return round(40 + (margin / 10.0) * 35)
        else:
            return round(max(0, 40 + (margin / 10.0) * 40))

    def _score_to_grade(self, score: float) -> str:
        if score >= 90:
            return "Excellent"
        elif score >= 75:
            return "Good"
        elif score >= 60:
            return "Fair"
        elif score >= 40:
            return "Poor"
        else:
            return "Critical"

    def _build_score_explanation(
        self, score: float, grade: str, sub_scores: List[EfficiencySubScore]
    ) -> str:
        explanation = f"{score:.0f}/100 — {grade}. "
        weaknesses = [s for s in sub_scores if s.has_data and s.score is not None and s.score < 70]
        strengths = [s for s in sub_scores if s.has_data and s.score is not None and s.score >= 85]

        if strengths:
            explanation += f"Strong performance in {', '.join(s.label.lower() for s in strengths)}. "
        if weaknesses:
            explanation += f"Below target in {', '.join(s.label.lower() for s in weaknesses)}."
        elif not weaknesses and not strengths:
            explanation += "Overall balanced performance across available metrics."

        return explanation.strip()

    # ══════════════════════════════════════════════════════════════
    # Section 7: Historical Comparisons
    # ══════════════════════════════════════════════════════════════

    def _compute_historical_comparisons(
        self, trip: Trip, expenses: Sequence[Expense],
        vehicle_trips: List[Trip], driver_trips: List[Trip],
        route_trips: List[Trip],
        hist_costs: Optional[dict[int, float]] = None,
    ) -> List[HistoricalComparison]:
        comparisons = []
        current_cost = sum(e.amount for e in expenses) if expenses else None
        distance = trip.actual_distance or self._get_planned_distance(trip)
        actual_duration = self._calc_duration_hours(trip.actual_start_time, trip.actual_end_time)

        # ── vs Same Vehicle (prefer distance-normalized ₹/km) ──
        if vehicle_trips and current_cost is not None:
            hist_cpk = []
            if distance and distance > 0:
                for t in vehicle_trips:
                    hc = self._estimate_trip_cost(t, hist_costs)
                    hd = t.actual_distance or t.planned_distance or t.route_distance_km
                    if hc and hc > 0 and hd and hd > 0:
                        hist_cpk.append(hc / hd)

            if hist_cpk:
                avg_cpk = sum(hist_cpk) / len(hist_cpk)
                curr_cpk = current_cost / distance
                variance_pct = ((curr_cpk - avg_cpk) / avg_cpk) * 100 if avg_cpk else None
                comparisons.append(HistoricalComparison(
                    metric="cost_per_km_vs_vehicle",
                    metric_label="Cost / km vs this vehicle's history",
                    current_value=round(curr_cpk, 2),
                    comparison_value=round(avg_cpk, 2),
                    comparison_label=f"Average of {len(hist_cpk)} previous trips",
                    variance_pct=round(variance_pct, 1) if variance_pct is not None else None,
                    unit="₹/km",
                    is_favorable=variance_pct is not None and variance_pct < 0,
                    sample_size=len(hist_cpk),
                ))
            else:
                vehicle_costs = [self._estimate_trip_cost(t, hist_costs) for t in vehicle_trips]
                vehicle_costs = [c for c in vehicle_costs if c is not None and c > 0]
                if vehicle_costs:
                    avg = sum(vehicle_costs) / len(vehicle_costs)
                    variance_pct = ((current_cost - avg) / avg) * 100 if avg else None
                    comparisons.append(HistoricalComparison(
                        metric="cost_vs_vehicle",
                        metric_label="Trip cost vs this vehicle's history",
                        current_value=round(current_cost, 2),
                        comparison_value=round(avg, 2),
                        comparison_label=f"Average of {len(vehicle_costs)} previous trips",
                        variance_pct=round(variance_pct, 1) if variance_pct is not None else None,
                        unit="₹",
                        is_favorable=variance_pct is not None and variance_pct < 0,
                        sample_size=len(vehicle_costs),
                    ))

        # ── Vehicle Fuel Mileage vs History ──
        if vehicle_trips and trip.actual_distance and trip.actual_fuel_liters and trip.actual_fuel_liters > 0:
            curr_kmpl = trip.actual_distance / trip.actual_fuel_liters
            hist_kmpl = [
                t.actual_distance / t.actual_fuel_liters
                for t in vehicle_trips
                if t.actual_distance and t.actual_distance > 0 and t.actual_fuel_liters and t.actual_fuel_liters > 0
            ]
            if hist_kmpl:
                avg_kmpl = sum(hist_kmpl) / len(hist_kmpl)
                var_pct = ((curr_kmpl - avg_kmpl) / avg_kmpl) * 100 if avg_kmpl else None
                comparisons.append(HistoricalComparison(
                    metric="mileage_vs_vehicle",
                    metric_label="Fuel efficiency vs this vehicle's history",
                    current_value=round(curr_kmpl, 2),
                    comparison_value=round(avg_kmpl, 2),
                    comparison_label=f"Average of {len(hist_kmpl)} trips",
                    variance_pct=round(var_pct, 1) if var_pct is not None else None,
                    unit="km/L",
                    is_favorable=var_pct is not None and var_pct > 0,
                    sample_size=len(hist_kmpl),
                ))

        # ── vs Same Driver (prefer average speed km/h when distances exist) ──
        if driver_trips and actual_duration is not None and actual_duration > 0:
            hist_speeds = []
            if trip.actual_distance and trip.actual_distance > 0:
                curr_speed = trip.actual_distance / actual_duration
                for t in driver_trips:
                    d_dur = self._calc_duration_hours(t.actual_start_time, t.actual_end_time)
                    if d_dur and d_dur > 0 and t.actual_distance and t.actual_distance > 0:
                        hist_speeds.append(t.actual_distance / d_dur)

            if hist_speeds:
                avg_spd = sum(hist_speeds) / len(hist_speeds)
                var_pct = ((curr_speed - avg_spd) / avg_spd) * 100 if avg_spd else None
                comparisons.append(HistoricalComparison(
                    metric="speed_vs_driver",
                    metric_label="Transit pace vs this driver's history",
                    current_value=round(curr_speed, 1),
                    comparison_value=round(avg_spd, 1),
                    comparison_label=f"Average of {len(hist_speeds)} previous trips",
                    variance_pct=round(var_pct, 1) if var_pct is not None else None,
                    unit="km/h",
                    is_favorable=var_pct is not None and var_pct > 0,
                    sample_size=len(hist_speeds),
                ))
            else:
                driver_durations = [
                    self._calc_duration_hours(t.actual_start_time, t.actual_end_time)
                    for t in driver_trips
                ]
                driver_durations = [d for d in driver_durations if d is not None and d > 0]
                if driver_durations:
                    avg_dur = sum(driver_durations) / len(driver_durations)
                    variance_pct = ((actual_duration - avg_dur) / avg_dur) * 100 if avg_dur else None
                    comparisons.append(HistoricalComparison(
                        metric="duration_vs_driver",
                        metric_label="Trip duration vs this driver's history",
                        current_value=round(actual_duration, 1),
                        comparison_value=round(avg_dur, 1),
                        comparison_label=f"Average of {len(driver_durations)} previous trips",
                        variance_pct=round(variance_pct, 1) if variance_pct is not None else None,
                        unit="hours",
                        is_favorable=variance_pct is not None and variance_pct < 0,
                        sample_size=len(driver_durations),
                    ))

        # ── vs Same Route ──
        if route_trips and current_cost is not None:
            route_costs = [self._estimate_trip_cost(t, hist_costs) for t in route_trips]
            route_costs = [c for c in route_costs if c is not None and c > 0]
            if route_costs:
                avg = sum(route_costs) / len(route_costs)
                variance_pct = ((current_cost - avg) / avg) * 100 if avg else None
                comparisons.append(HistoricalComparison(
                    metric="cost_vs_route",
                    metric_label="Trip cost vs same route history",
                    current_value=round(current_cost, 2),
                    comparison_value=round(avg, 2),
                    comparison_label=f"Average of {len(route_costs)} trips on this route",
                    variance_pct=round(variance_pct, 1) if variance_pct is not None else None,
                    unit="₹",
                    is_favorable=variance_pct is not None and variance_pct < 0,
                    sample_size=len(route_costs),
                ))

        return comparisons

    def _estimate_trip_cost(self, trip: Trip, hist_costs: Optional[dict[int, float]] = None) -> Optional[float]:
        """Estimate a historical trip's cost, preferring actual approved expenses over planned_cost."""
        if hist_costs and trip.id in hist_costs:
            return hist_costs[trip.id]
        return trip.planned_cost

    async def _get_historical_expenses_for_trip(self, trip_id: int) -> float:
        """Load actual expenses for a historical trip."""
        try:
            expenses = await self.uow.repositories.expense.get_expenses_by_trip(trip_id)
            return sum(e.amount for e in expenses if e.status == ExpenseStatus.APPROVED)
        except Exception:
            return 0

    def _calc_avg_trip_cost_from_history(self, trips: List[Trip], hist_costs: Optional[dict[int, float]] = None) -> Optional[float]:
        """Calculate average cost from historical trips using real expenses where available."""
        costs = [self._estimate_trip_cost(t, hist_costs) for t in trips]
        costs = [c for c in costs if c is not None and c > 0]
        if not costs:
            return None
        return sum(costs) / len(costs)

    # ══════════════════════════════════════════════════════════════
    # Section 8: Recommendations
    # ══════════════════════════════════════════════════════════════

    def _generate_recommendations(self, insights: List[Insight]) -> List[Recommendation]:
        """Generate actionable recommendations from detected anomalies."""
        recommendations = []
        priority = 1

        for insight in sorted(insights, key=lambda i: (
            0 if i.severity == InsightSeverity.CRITICAL else
            1 if i.severity == InsightSeverity.WARNING else 2
        )):
            rec = self._insight_to_recommendation(insight, priority)
            if rec:
                recommendations.append(rec)
                priority += 1

        return recommendations

    def _insight_to_recommendation(self, insight: Insight, priority: int) -> Optional[Recommendation]:
        """Map an insight to an actionable recommendation."""
        templates = {
            InsightType.FUEL_ANOMALY: (
                "Investigate fuel consumption",
                "Review fuel transactions, sensor data, and driver behaviour for this trip. "
                "Compare with the vehicle's baseline consumption on similar routes."
            ),
            InsightType.FUEL_THEFT: (
                "Audit fuel tank drops & pump receipts",
                "Inspect static tank drop alerts and compare pump receipt liters against tank sensor increments."
            ),
            InsightType.EXCESSIVE_IDLING: (
                "Coach driver on idle shutdown",
                "Review stationary engine-on periods at loading docks or rest stops to cut avoidable diesel waste."
            ),
            InsightType.EMPTY_RETURN: (
                "Source a return load before destination arrival",
                "Pair this corridor with a backhaul opportunity so empty repositioning costs don't erode route profitability."
            ),
            InsightType.DURATION_ANOMALY: (
                "Review trip delays",
                "Investigate the cause of the extended trip duration. Check for detention at "
                "loading/unloading points, route delays, or driver rest violations."
            ),
            InsightType.DISTANCE_ANOMALY: (
                "Review route deviation",
                "Verify if the additional distance was due to road closures, GPS inaccuracy, "
                "or unauthorized route changes."
            ),
            InsightType.DETENTION: (
                "Address detention charges",
                "Review detention events at loading/unloading points. Consider negotiating "
                "better unloading schedules or detention fee terms with the client."
            ),
            InsightType.EXPENSE_ANOMALY: (
                "Review submitted expenses",
                "Driver-reported expenses were significantly above historical averages. "
                "Verify receipts and cross-check with fuel/toll records."
            ),
            InsightType.COST_OVERRUN: (
                "Analyse cost overrun",
                "Total trip cost exceeded the planned budget. Review the cost breakdown "
                "to identify the largest contributing categories."
            ),
        }

        template = templates.get(insight.insight_type)
        if not template:
            return None

        return Recommendation(
            priority=priority,
            title=template[0],
            description=template[1],
            related_insight_type=insight.insight_type,
        )

    # ══════════════════════════════════════════════════════════════
    # Data Quality Assessment
    # ══════════════════════════════════════════════════════════════

    def _assess_data_quality(
        self, trip: Trip, expenses: Sequence[Expense],
        fuel_transactions: Sequence[FuelTransaction],
    ) -> DataQuality:
        signals = 0
        if trip.revenue is not None:
            signals += 1
        if expenses:
            signals += 1
        if self._get_planned_distance(trip) and trip.actual_distance:
            signals += 1
        if self._get_planned_duration(trip) and self._calc_duration_hours(trip.actual_start_time, trip.actual_end_time):
            signals += 1
        if fuel_transactions:
            signals += 1
        if self._get_planned_cost(trip):
            signals += 1

        if signals >= 5:
            return DataQuality.HIGH
        elif signals >= 3:
            return DataQuality.MEDIUM
        elif signals >= 1:
            return DataQuality.LOW
        else:
            return DataQuality.INSUFFICIENT

    # ══════════════════════════════════════════════════════════════
    # Utility Helpers
    # ══════════════════════════════════════════════════════════════

    @staticmethod
    def _calc_duration_hours(
        start: Optional[datetime], end: Optional[datetime]
    ) -> Optional[float]:
        if not start or not end:
            return None
        s = start.replace(tzinfo=None) if start.tzinfo else start
        e = end.replace(tzinfo=None) if end.tzinfo else end
        delta = e - s
        return delta.total_seconds() / 3600

    @staticmethod
    def _calc_variance(
        planned: Optional[float], actual: Optional[float],
        warning_pct: float = 10.0, critical_pct: float = 25.0,
    ) -> tuple[Optional[float], Optional[float], InsightSeverity]:
        if planned is None or actual is None:
            return None, None, InsightSeverity.INFO
        variance = actual - planned
        variance_pct = (variance / planned * 100) if planned != 0 else None
        severity = InsightSeverity.INFO
        if variance_pct is not None:
            if abs(variance_pct) > critical_pct:
                severity = InsightSeverity.CRITICAL
            elif abs(variance_pct) > warning_pct:
                severity = InsightSeverity.WARNING
            variance_pct = round(variance_pct, 1)
        return variance, variance_pct, severity

    @staticmethod
    def _estimate_fuel_cost_impact(
        excess_liters: float,
        expenses: Sequence[Expense],
        fuel_transactions: Optional[Sequence[FuelTransaction]] = None,
    ) -> Optional[float]:
        """Estimate the cost impact of excess fuel consumption using verified rates."""
        # 1. Derive effective per-liter rate from real fuel transactions during trip
        if fuel_transactions:
            valid_txns = []
            for t in fuel_transactions:
                txn_cost = getattr(t, "total_cost", None)
                if txn_cost is None:
                    txn_cost = getattr(t, "cost", None)
                liters = getattr(t, "amount_liters", None)
                if txn_cost is not None and liters and liters > 0:
                    valid_txns.append((float(txn_cost), float(liters)))
            if valid_txns:
                total_cost = sum(c for c, _ in valid_txns)
                total_liters = sum(l for _, l in valid_txns)
                if total_liters > 0:
                    avg_rate = total_cost / total_liters
                    return round(excess_liters * avg_rate, 2)

        # 2. Try to derive from expenses if volume is recorded in expense metadata
        fuel_expenses = [e for e in expenses if e.category and e.category.value == "FUEL"]
        if fuel_expenses:
            total_fuel_cost = sum(e.amount for e in fuel_expenses)
            total_fuel_liters = 0.0
            for e in fuel_expenses:
                meta = getattr(e, "metadata_json", None) or getattr(e, "notes", None) or {}
                if isinstance(meta, dict) and "liters" in meta:
                    try:
                        total_fuel_liters += float(meta["liters"])
                    except (ValueError, TypeError):
                        pass
            if total_fuel_liters > 0:
                avg_rate = total_fuel_cost / total_fuel_liters
                return round(excess_liters * avg_rate, 2)

        # 3. Fallback to centralized benchmark from config
        from services.trip_intelligence_config import intelligence_config
        per_liter = intelligence_config.default_fuel_price_per_liter
        return round(excess_liters * per_liter, 2)
