"""
FleetGuard — Live Trip Intelligence Service

Monitors IN_PROGRESS trips, calculates projected profitability, and
determines real-time health (ON_TRACK, AT_RISK, CRITICAL).
"""

from typing import List, Optional, Tuple
from datetime import datetime, timezone, timedelta
import polyline as polyline_codec
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, desc

from models.trip_domain import Trip, TripStatus
from models.expense_domain import Expense, ExpenseStatus
from models.location_tracking import VehicleCurrentLocation, DriverLocation
from models.route_domain import RouteVersion, RouteVersionStatus, RouteDeviationEvent, DeviationStatus, DeviationSeverity as RouteDevSeverity
from schemas.live_trip_intelligence import (
    LiveTripIntelligenceResponse,
    TripHealthStatus,
    Deviation,
    DeviationSeverity
)
from services.trip_intelligence_config import intelligence_config, load_company_intelligence_config
from services.deviation_service import haversine_distance, point_to_segment_distance


UPFRONT_EXPENSE_CATEGORIES = {"FUEL", "DRIVER_ADVANCE", "LOADING"}


class LiveTripIntelligenceService:
    def __init__(self, db: AsyncSession):
        self.db = db

    @staticmethod
    def _remaining_route_distance_km(
        curr_lat: float,
        curr_lng: float,
        encoded_polyline: Optional[str],
        dest_lat: Optional[float],
        dest_lng: Optional[float],
    ) -> Optional[float]:
        """Project current GPS coordinate onto the planned route polyline to compute road remaining km."""
        if encoded_polyline:
            try:
                coords: List[Tuple[float, float]] = polyline_codec.decode(encoded_polyline)
                if len(coords) >= 2:
                    best_idx = 0
                    best_dist = float("inf")
                    for i in range(len(coords) - 1):
                        d = point_to_segment_distance(
                            curr_lat, curr_lng,
                            coords[i][0], coords[i][1],
                            coords[i + 1][0], coords[i + 1][1],
                        )
                        if d < best_dist:
                            best_dist = d
                            best_idx = i
                    # Distance from current position to end of matched segment + all subsequent segments
                    rem_m = haversine_distance(curr_lat, curr_lng, coords[best_idx + 1][0], coords[best_idx + 1][1])
                    for j in range(best_idx + 1, len(coords) - 1):
                        rem_m += haversine_distance(coords[j][0], coords[j][1], coords[j + 1][0], coords[j + 1][1])
                    return round(rem_m / 1000.0, 2)
            except Exception:
                pass

        if dest_lat is not None and dest_lng is not None:
            return round(haversine_distance(curr_lat, curr_lng, dest_lat, dest_lng) / 1000.0, 2)
        return None

    async def compute_live_health(self, trip: Trip) -> LiveTripIntelligenceResponse:
        # 1. Base Variables & Tenant Config
        cfg = await load_company_intelligence_config(self.db, trip.company_id)
        now = datetime.now(timezone.utc)
        deviations: List[Deviation] = []
        warnings: List[str] = []
        
        # 2. Extract original expectations from snapshot (if available)
        snapshot = trip.intelligence_snapshot or {}
        has_snapshot = bool(snapshot)
        
        expected_rev = trip.expected_revenue or trip.revenue
        expected_cost = trip.expected_cost or trip.planned_cost or snapshot.get("expected_total_cost")
        expected_profit = trip.expected_profit
        if expected_profit is None and expected_rev is not None and expected_cost is not None:
            expected_profit = expected_rev - expected_cost
        expected_duration_hours = snapshot.get("expected_duration_hours") or trip.route_duration_hours
        expected_distance = snapshot.get("expected_distance") or trip.route_distance_km or trip.planned_distance
        
        # 3. Calculate Actuals so far
        elapsed_hours = None
        if trip.actual_start_time:
            elapsed_td = now - trip.actual_start_time
            elapsed_hours = elapsed_td.total_seconds() / 3600.0
            
        # Actual approved cost so far grouped by category (preventing upfront fuel fills from blowing up projections)
        stmt = select(Expense.category, func.sum(Expense.amount)).where(
            Expense.trip_id == trip.id,
            Expense.status == ExpenseStatus.APPROVED,
        ).group_by(Expense.category)
        res = await self.db.execute(stmt)
        cat_rows = res.all()
        upfront_spent = 0.0
        running_spent = 0.0
        for cat, amt in cat_rows:
            val = float(amt or 0.0)
            cat_str = cat.value if hasattr(cat, "value") else str(cat or "")
            if cat_str.upper() in UPFRONT_EXPENSE_CATEGORIES:
                upfront_spent += val
            else:
                running_spent += val
        actual_cost_so_far = round(upfront_spent + running_spent, 2)

        # Surface pending/submitted unapproved expenses as a non-contaminating warning
        pend_stmt = select(func.sum(Expense.amount)).where(
            Expense.trip_id == trip.id,
            Expense.status.in_([ExpenseStatus.PENDING, ExpenseStatus.SUBMITTED]),
        )
        pending_amt = float((await self.db.execute(pend_stmt)).scalar() or 0.0)
        if pending_amt > 0:
            warnings.append(
                f"₹{pending_amt:,.0f} in pending/submitted expenses awaiting approval (excluded from actual cost)."
            )

        # Fetch active approved polyline if available
        active_polyline = trip.route_polyline
        if trip.approved_route_version_id:
            rv = await self.db.get(RouteVersion, trip.approved_route_version_id)
            if rv and rv.polyline:
                active_polyline = rv.polyline

        # Check vehicle or driver current GPS coordinates for spatial progress
        curr_lat, curr_lng = None, None
        if trip.vehicle_id:
            v_res = await self.db.execute(
                select(VehicleCurrentLocation).where(VehicleCurrentLocation.vehicle_id == trip.vehicle_id)
            )
            v_loc = v_res.scalars().first()
            if v_loc and v_loc.latitude is not None and v_loc.longitude is not None:
                curr_lat, curr_lng = v_loc.latitude, v_loc.longitude

        if curr_lat is None and trip.driver_id:
            d_res = await self.db.execute(
                select(DriverLocation).where(DriverLocation.driver_id == trip.driver_id).order_by(desc(DriverLocation.timestamp)).limit(1)
            )
            d_loc = d_res.scalars().first()
            if d_loc and d_loc.latitude is not None and d_loc.longitude is not None:
                curr_lat, curr_lng = d_loc.latitude, d_loc.longitude

        # Route-snapped spatial progress calculation
        dist_remaining_fraction: Optional[float] = None
        remaining_km: Optional[float] = None
        if curr_lat is not None and curr_lng is not None and (active_polyline or (trip.destination_lat and trip.destination_lng)):
            remaining_km = self._remaining_route_distance_km(
                curr_lat, curr_lng, active_polyline, trip.destination_lat, trip.destination_lng
            )
            if remaining_km is not None:
                total_km = expected_distance or trip.planned_distance or (remaining_km + (trip.actual_distance or 0.0))
                if total_km and total_km > 0:
                    dist_remaining_fraction = max(0.0, min(1.0, remaining_km / total_km))

        time_remaining_fraction: Optional[float] = None
        if expected_duration_hours and elapsed_hours is not None:
            if elapsed_hours >= expected_duration_hours:
                time_remaining_fraction = 0.0
            else:
                time_remaining_fraction = max(0.0, 1.0 - (elapsed_hours / expected_duration_hours))

        # Combined remaining progress fraction
        if dist_remaining_fraction is not None and time_remaining_fraction is not None:
            pct_remaining = 0.7 * dist_remaining_fraction + 0.3 * time_remaining_fraction
        elif dist_remaining_fraction is not None:
            pct_remaining = dist_remaining_fraction
        elif time_remaining_fraction is not None:
            pct_remaining = time_remaining_fraction
        else:
            pct_remaining = 0.5 if elapsed_hours else 1.0
        
        # 4. Category-Aware Cost Projections
        projected_total_cost = None
        estimated_remaining_cost = None
        projected_profit = None
        profit_erosion = None
        profit_erosion_pct = None
        
        if expected_cost is not None and pct_remaining is not None:
            progress = max(0.0, 1.0 - pct_remaining)
            expected_upfront = float(snapshot.get("expected_fuel_cost") or (expected_cost * 0.60))
            expected_upfront = min(expected_cost, max(0.0, expected_upfront))
            expected_running = max(0.0, expected_cost - expected_upfront)

            # Upfront costs (diesel fills, advances, loading) don't scale up with remaining distance
            rem_upfront = max(0.0, expected_upfront - upfront_spent)
            # Running costs scale with remaining trip progress + observed burn rate
            if progress >= 0.20 and running_spent > 0:
                observed_running_total = running_spent / progress
                rem_running = max(
                    0.0,
                    (0.5 * (running_spent + expected_running * pct_remaining) + 0.5 * observed_running_total) - running_spent,
                )
            else:
                rem_running = max(0.0, expected_running * pct_remaining)

            estimated_remaining_cost = round(rem_upfront + rem_running, 2)
            projected_total_cost = round(actual_cost_so_far + estimated_remaining_cost, 2)
            
        elif expected_cost is not None:
            estimated_remaining_cost = max(0.0, expected_cost - actual_cost_so_far)
            projected_total_cost = round(actual_cost_so_far + estimated_remaining_cost, 2)
            
        if projected_total_cost is not None and expected_rev is not None:
            projected_profit = round(expected_rev - projected_total_cost, 2)
            
            if expected_profit is not None:
                profit_erosion = round(expected_profit - projected_profit, 2)
                if expected_profit > 0:
                    profit_erosion_pct = round((profit_erosion / expected_profit) * 100, 1)
                else:
                    profit_erosion_pct = 0.0

        # 5. Deviations
        # Cost Deviation
        if expected_cost and projected_total_cost and projected_total_cost > expected_cost:
            var_pct = round(((projected_total_cost - expected_cost) / expected_cost) * 100, 1)
            if var_pct >= cfg.cost_variance_warning_pct:
                sev = DeviationSeverity.CRITICAL if var_pct >= 20 else DeviationSeverity.WARNING
                deviations.append(Deviation(
                    metric="Total Cost", severity=sev, expected=expected_cost, actual=projected_total_cost,
                    variance_pct=var_pct, description=f"Projected cost exceeds expectation by {var_pct:.1f}%."
                ))
                
        # Time Deviation (actual overdue OR pace-projected delay)
        est_remaining_hours = None
        if expected_duration_hours and elapsed_hours is not None:
            if elapsed_hours > expected_duration_hours:
                var_pct = round(((elapsed_hours - expected_duration_hours) / expected_duration_hours) * 100, 1)
                sev = DeviationSeverity.CRITICAL if var_pct >= cfg.duration_variance_critical_pct else DeviationSeverity.WARNING
                deviations.append(Deviation(
                    metric="Duration", severity=sev, expected=expected_duration_hours, actual=round(elapsed_hours, 1),
                    variance_pct=var_pct, description=f"Trip is running behind schedule by {var_pct:.1f}%."
                ))
                est_remaining_hours = max(0.5, (remaining_km / cfg.default_avg_speed_kmph) if remaining_km else 0.0)
            else:
                # Pace-adjusted remaining ETA forecast when spatial data is available
                if remaining_km is not None and expected_distance and expected_distance > 0 and elapsed_hours >= 1.0:
                    traveled_km = max(0.0, expected_distance - remaining_km)
                    if traveled_km >= 20.0:
                        obs_speed = max(20.0, min(85.0, traveled_km / elapsed_hours))
                        est_remaining_hours = round(remaining_km / obs_speed, 2)
                        projected_dur = elapsed_hours + est_remaining_hours
                        proj_var_pct = round(((projected_dur - expected_duration_hours) / expected_duration_hours) * 100, 1)
                        if proj_var_pct >= cfg.duration_variance_warning_pct:
                            sev = DeviationSeverity.CRITICAL if proj_var_pct >= cfg.duration_variance_critical_pct else DeviationSeverity.WARNING
                            deviations.append(Deviation(
                                metric="Pace / Projected ETA",
                                severity=sev,
                                expected=round(expected_duration_hours, 1),
                                actual=round(projected_dur, 1),
                                variance_pct=proj_var_pct,
                                description=f"Current pace ({obs_speed:.0f} km/h) projects +{proj_var_pct:.0f}% total trip duration.",
                            ))
                if est_remaining_hours is None:
                    est_remaining_hours = max(0.0, expected_duration_hours - elapsed_hours)

        # Stationary / Detention Risk Detection from recent GPS pings
        if trip.status == TripStatus.IN_PROGRESS and trip.driver_id and elapsed_hours and elapsed_hours >= 1.0:
            idle_cutoff = now - timedelta(minutes=60)
            pings_stmt = (
                select(DriverLocation)
                .where(
                    DriverLocation.driver_id == trip.driver_id,
                    DriverLocation.timestamp >= idle_cutoff,
                )
                .order_by(DriverLocation.timestamp)
            )
            recent_pings = (await self.db.execute(pings_stmt)).scalars().all()
            if len(recent_pings) >= 3:
                first_p, last_p = recent_pings[0], recent_pings[-1]
                t1 = first_p.timestamp.replace(tzinfo=timezone.utc) if first_p.timestamp.tzinfo is None else first_p.timestamp
                t2 = last_p.timestamp.replace(tzinfo=timezone.utc) if last_p.timestamp.tzinfo is None else last_p.timestamp
                span_min = (t2 - t1).total_seconds() / 60.0
                if span_min >= 45.0:
                    disp_m = haversine_distance(first_p.latitude, first_p.longitude, last_p.latitude, last_p.longitude)
                    if disp_m < 150.0:
                        deviations.append(Deviation(
                            metric="Stationary / Detention",
                            severity=DeviationSeverity.WARNING,
                            expected=0.0,
                            actual=round(span_min, 0),
                            variance_pct=round((span_min / 45.0) * 100, 1),
                            description=f"Vehicle stationary (<150m movement) for {span_min:.0f} minutes while IN_PROGRESS.",
                        ))

        # Corridor Deviation (from RouteDeviationEvent table)
        dev_stmt = select(RouteDeviationEvent).where(
            RouteDeviationEvent.trip_id == trip.id,
            RouteDeviationEvent.status.in_([
                DeviationStatus.SUSPECTED,
                DeviationStatus.CONFIRMED,
                DeviationStatus.OBSTRUCTION_REPORTED
            ])
        ).order_by(desc(RouteDeviationEvent.id))
        dev_res = await self.db.execute(dev_stmt)
        active_route_devs = dev_res.scalars().all()
        for rd in active_route_devs:
            sev = DeviationSeverity.CRITICAL if rd.severity == RouteDevSeverity.CRITICAL else DeviationSeverity.WARNING
            deviations.append(Deviation(
                metric="Route Corridor",
                severity=sev,
                expected=0.0,
                actual=round(rd.distance_from_route_meters, 1),
                variance_pct=round((rd.distance_from_route_meters / 200.0) * 100, 1),
                description=f"Route deviation {rd.status.value}: {rd.distance_from_route_meters:.0f}m from planned corridor."
            ))

        # 6. Health Status Logic
        status = TripHealthStatus.ON_TRACK
        
        if not has_snapshot or profit_erosion_pct is None:
            warnings.append("Insufficient data to calculate live health accurately.")
        else:
            has_critical = any(d.severity == DeviationSeverity.CRITICAL for d in deviations)
            has_warning = any(d.severity == DeviationSeverity.WARNING for d in deviations)
            
            if profit_erosion_pct >= cfg.profit_erosion_critical_pct or has_critical:
                status = TripHealthStatus.CRITICAL
            elif profit_erosion_pct >= cfg.profit_erosion_warning_pct or has_warning:
                status = TripHealthStatus.AT_RISK
                
        return LiveTripIntelligenceResponse(
            trip_id=trip.id,
            trip_business_id=trip.trip_id,
            health_status=status,
            expected_duration_hours=expected_duration_hours,
            elapsed_hours=elapsed_hours,
            estimated_remaining_hours=est_remaining_hours,
            expected_distance=expected_distance,
            actual_distance=trip.actual_distance or (round(max(0.0, expected_distance - remaining_km), 2) if expected_distance and remaining_km is not None else None),
            expected_revenue=expected_rev,
            expected_total_cost=expected_cost,
            actual_cost_so_far=actual_cost_so_far,
            estimated_remaining_cost=estimated_remaining_cost,
            projected_total_cost=projected_total_cost,
            expected_profit=expected_profit,
            projected_profit=projected_profit,
            profit_erosion=profit_erosion,
            profit_erosion_pct=profit_erosion_pct,
            deviations=deviations,
            warnings=warnings,
            intelligence_version=trip.intelligence_version or cfg.intelligence_version,
            snapshot_available=has_snapshot,
            calculated_at=now
        )
