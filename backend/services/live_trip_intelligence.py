"""
FleetGuard — Live Trip Intelligence Service

Monitors IN_PROGRESS trips, calculates projected profitability, and
determines real-time health (ON_TRACK, AT_RISK, CRITICAL).
"""

from typing import List, Optional
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, desc

from models.trip_domain import Trip, TripStatus
from models.expense_domain import Expense, ExpenseStatus
from models.location_tracking import VehicleCurrentLocation, DriverLocation
from models.route_domain import RouteDeviationEvent, DeviationStatus, DeviationSeverity as RouteDevSeverity
from schemas.live_trip_intelligence import (
    LiveTripIntelligenceResponse,
    TripHealthStatus,
    Deviation,
    DeviationSeverity
)
from services.trip_intelligence_config import intelligence_config
from services.deviation_service import haversine_distance


class LiveTripIntelligenceService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def compute_live_health(self, trip: Trip) -> LiveTripIntelligenceResponse:
        # 1. Base Variables
        now = datetime.now(timezone.utc)
        deviations: List[Deviation] = []
        warnings: List[str] = []
        
        # 2. Extract original expectations from snapshot (if available)
        snapshot = trip.intelligence_snapshot or {}
        has_snapshot = bool(snapshot)
        
        expected_rev = trip.expected_revenue
        expected_cost = trip.expected_cost
        expected_profit = trip.expected_profit
        expected_duration_hours = snapshot.get("expected_duration_hours")
        expected_distance = snapshot.get("expected_distance")
        
        # 3. Calculate Actuals so far
        elapsed_hours = None
        if trip.actual_start_time:
            elapsed_td = now - trip.actual_start_time
            elapsed_hours = elapsed_td.total_seconds() / 3600.0
            
        # Actual cost so far (include approved and submitted/pending expenses for realistic live view)
        stmt = select(func.sum(Expense.amount)).where(
            Expense.trip_id == trip.id,
            Expense.status.in_([ExpenseStatus.APPROVED, ExpenseStatus.PENDING, ExpenseStatus.SUBMITTED])
        )
        res = await self.db.execute(stmt)
        actual_cost_so_far = res.scalar() or 0.0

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

        # Spatial progress calculation
        dist_remaining_fraction: Optional[float] = None
        if curr_lat is not None and curr_lng is not None and trip.destination_lat and trip.destination_lng:
            remaining_m = haversine_distance(curr_lat, curr_lng, trip.destination_lat, trip.destination_lng)
            remaining_km = remaining_m / 1000.0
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
        
        # 4. Projections
        projected_total_cost = None
        estimated_remaining_cost = None
        projected_profit = None
        profit_erosion = None
        profit_erosion_pct = None
        
        if expected_cost is not None and pct_remaining is not None:
            progress = max(0.0, 1.0 - pct_remaining)
            if progress >= 0.15 and actual_cost_so_far > 0:
                # Substantial trip progress observed: factor in observed run-rate to prevent upfront double-counting
                observed_run_rate = actual_cost_so_far / progress
                projected_total_cost = round(
                    max(actual_cost_so_far, 0.5 * (actual_cost_so_far + expected_cost * pct_remaining) + 0.5 * observed_run_rate),
                    2
                )
            else:
                # Early in trip: remaining unspent expected cost
                base_remaining = max(0.0, expected_cost * pct_remaining)
                offset_factor = 1.0 - min(1.0, actual_cost_so_far / max(expected_cost, 1.0))
                projected_total_cost = round(
                    max(actual_cost_so_far, actual_cost_so_far + base_remaining * offset_factor),
                    2
                )
            estimated_remaining_cost = round(max(0.0, projected_total_cost - actual_cost_so_far), 2)
            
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
            if var_pct >= intelligence_config.cost_variance_warning_pct:
                sev = DeviationSeverity.CRITICAL if var_pct >= 20 else DeviationSeverity.WARNING
                deviations.append(Deviation(
                    metric="Total Cost", severity=sev, expected=expected_cost, actual=projected_total_cost,
                    variance_pct=var_pct, description=f"Projected cost exceeds expectation by {var_pct:.1f}%."
                ))
                
        # Time Deviation
        if expected_duration_hours and elapsed_hours:
            if elapsed_hours > expected_duration_hours:
                var_pct = round(((elapsed_hours - expected_duration_hours) / expected_duration_hours) * 100, 1)
                sev = DeviationSeverity.CRITICAL if var_pct >= intelligence_config.duration_variance_critical_pct else DeviationSeverity.WARNING
                deviations.append(Deviation(
                    metric="Duration", severity=sev, expected=expected_duration_hours, actual=round(elapsed_hours, 1),
                    variance_pct=var_pct, description=f"Trip is running behind schedule by {var_pct:.1f}%."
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
            
            if profit_erosion_pct >= intelligence_config.profit_erosion_critical_pct or has_critical:
                status = TripHealthStatus.CRITICAL
            elif profit_erosion_pct >= intelligence_config.profit_erosion_warning_pct or has_warning:
                status = TripHealthStatus.AT_RISK
                
        return LiveTripIntelligenceResponse(
            trip_id=trip.id,
            trip_business_id=trip.trip_id,
            health_status=status,
            expected_duration_hours=expected_duration_hours,
            elapsed_hours=elapsed_hours,
            estimated_remaining_hours=max(0.0, expected_duration_hours - elapsed_hours) if expected_duration_hours and elapsed_hours else None,
            expected_distance=expected_distance,
            actual_distance=trip.actual_distance,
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
            intelligence_version=trip.intelligence_version or intelligence_config.intelligence_version,
            snapshot_available=has_snapshot,
            calculated_at=now
        )
