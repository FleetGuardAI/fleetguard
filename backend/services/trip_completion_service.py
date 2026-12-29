import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, List, Optional
from sqlalchemy import select, and_, or_, asc
from sqlalchemy.ext.asyncio import AsyncSession
from database import bind_session_tenant
from models.trip_domain import Trip
from models.location_tracking import DriverLocation, VehicleLocation
from models.fuel_log import FuelLog
from models.fuel_domain import FuelTransaction, FuelTransactionType
from infrastructure.intelligence.route_domain.checks.deviation import haversine_distance

logger = logging.getLogger(__name__)


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class TripCompletionService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.last_signal_gaps: List[dict[str, Any]] = []

    @classmethod
    async def run_telemetry_finalization_task(cls, trip_id: int, company_id: Optional[int] = None):
        """Safe wrapper for BackgroundTasks to manage its own DB session."""
        from database import async_session_factory
        async with async_session_factory() as session:
            if company_id is not None:
                await bind_session_tenant(session, company_id)
            svc = cls(session)
            try:
                await svc.finalize_trip_telemetry(trip_id, company_id=company_id)
            except Exception as e:
                logger.exception(f"Unexpected crash in run_telemetry_finalization_task for trip {trip_id}: {e}")

    async def finalize_trip_telemetry(self, trip_id: int, company_id: Optional[int] = None):
        """
        Calculates canonical GPS distance and fuel consumption for a completed trip.
        Must be called during the trip completion lifecycle.
        Locks/freezes telemetry once established to prevent backdated GPS poisoning (FG-SEC-035).
        """
        if company_id is not None:
            await bind_session_tenant(self.db, company_id)
        trip = await self.db.get(Trip, trip_id)
        if not trip:
            return
        if trip.company_id is not None:
            await bind_session_tenant(self.db, trip.company_id)

        # FG-SEC-035: Lock/freeze trip telemetry once finalized against retroactive injection
        if trip.actual_distance is not None and trip.actual_fuel_liters is not None:
            logger.info(f"Trip {trip_id} telemetry already finalized. Preserving frozen values.")
            return

        if trip.actual_start_time and trip.actual_end_time:
            # 1. GPS Distance Calculation (freeze if already calculated)
            if trip.actual_distance is None:
                try:
                    id_conditions = []
                    if trip.driver_id:
                        id_conditions.append(DriverLocation.driver_id == trip.driver_id)
                    id_conditions.append(DriverLocation.trip_id == str(trip.id))
                    id_conditions.append(DriverLocation.trip_id == trip.trip_id)

                    stmt_loc = (
                        select(DriverLocation)
                        .where(
                            and_(
                                DriverLocation.company_id == trip.company_id,
                                or_(*id_conditions),
                                DriverLocation.timestamp >= trip.actual_start_time,
                                DriverLocation.timestamp <= trip.actual_end_time
                            )
                        )
                        .order_by(asc(DriverLocation.timestamp))
                    )
                    loc_result = await self.db.execute(stmt_loc)
                    phone_locs = loc_result.scalars().all()

                    hw_locs = []
                    if trip.vehicle_id:
                        stmt_hw = (
                            select(VehicleLocation)
                            .where(
                                and_(
                                    VehicleLocation.company_id == trip.company_id,
                                    VehicleLocation.vehicle_id == trip.vehicle_id,
                                    VehicleLocation.timestamp >= trip.actual_start_time,
                                    VehicleLocation.timestamp <= trip.actual_end_time,
                                )
                            )
                            .order_by(asc(VehicleLocation.timestamp))
                        )
                        hw_locs = (await self.db.execute(stmt_hw)).scalars().all()

                    class _TelemetryPt:
                        def __init__(self, lat: float, lng: float, acc: Optional[float], ts: datetime, priority: int):
                            self.latitude = lat
                            self.longitude = lng
                            self.accuracy = acc
                            self.timestamp = ts
                            self.priority = priority  # 0 = hardware, 1 = phone

                    merged_raw: List[_TelemetryPt] = []
                    for r in hw_locs:
                        r_ts = _as_utc(r.timestamp)
                        if r_ts is not None:
                            merged_raw.append(
                                _TelemetryPt(float(r.latitude), float(r.longitude), getattr(r, "accuracy", None), r_ts, 0)
                            )
                    for r in phone_locs:
                        r_ts = _as_utc(r.timestamp)
                        if r_ts is not None:
                            merged_raw.append(
                                _TelemetryPt(float(r.latitude), float(r.longitude), getattr(r, "accuracy", None), r_ts, 1)
                            )

                    # Sort chronologically, preferring hardware over phone at equal timestamps
                    merged_raw.sort(key=lambda pt: (pt.timestamp, pt.priority))

                    locations: List[_TelemetryPt] = []
                    for pt in merged_raw:
                        if abs(pt.latitude) < 0.001 and abs(pt.longitude) < 0.001:
                            continue
                        if pt.accuracy is not None and pt.accuracy > 200:
                            continue
                        if locations and abs((pt.timestamp - locations[-1].timestamp).total_seconds()) <= 15.0:
                            # Prefer hardware point over phone point inside same 15s window without double-counting
                            if pt.priority < locations[-1].priority:
                                locations[-1] = pt
                            continue
                        locations.append(pt)

                    self.last_signal_gaps = []
                    if locations and len(locations) > 1:
                        total_distance_km = 0.0
                        prev_loc = None

                        for loc in locations:
                            if prev_loc is not None:
                                dt_sec = (loc.timestamp - prev_loc.timestamp).total_seconds()
                                if dt_sec <= 0:
                                    continue
                                dist_m = haversine_distance(
                                    prev_loc.latitude, prev_loc.longitude,
                                    loc.latitude, loc.longitude
                                )
                                dist_km = dist_m / 1000.0
                                time_diff_hours = dt_sec / 3600.0
                                speed_kmh = dist_km / time_diff_hours

                                if dt_sec >= 900 and dist_km >= 10.0 and speed_kmh < 160.0:
                                    gap_info = {
                                        "from_ts": prev_loc.timestamp.isoformat(),
                                        "to_ts": loc.timestamp.isoformat(),
                                        "duration_minutes": round(dt_sec / 60.0, 1),
                                        "distance_km": round(dist_km, 2),
                                    }
                                    self.last_signal_gaps.append(gap_info)
                                    logger.info(
                                        "Trip %s GPS signal gap recorded: %.2f km over %.1f min",
                                        trip_id,
                                        dist_km,
                                        dt_sec / 60.0,
                                    )

                                if 0 < dist_km < 1000 and speed_kmh < 160:
                                    total_distance_km += dist_km
                                    prev_loc = loc
                                elif dist_km == 0:
                                    prev_loc = loc
                            else:
                                prev_loc = loc

                        if total_distance_km > 0:
                            trip.actual_distance = total_distance_km
                    elif not locations:
                        if trip.actual_distance is None:
                            trip.actual_distance = None
                except Exception as e:
                    logger.error(f"GPS aggregation failed for trip {trip_id}: {e}")
            else:
                logger.info(f"Trip {trip_id} actual_distance already established. Telemetry frozen.")

            # 2. Fuel Consumption Calculation (freeze if already calculated)
            if trip.actual_fuel_liters is None:
                try:
                    stmt_fuel = (
                        select(FuelLog)
                        .where(
                            and_(
                                FuelLog.vehicle_id == trip.vehicle_id,
                                FuelLog.timestamp >= trip.actual_start_time,
                                FuelLog.timestamp <= trip.actual_end_time
                            )
                        )
                        .order_by(asc(FuelLog.timestamp))
                    )
                    fuel_result = await self.db.execute(stmt_fuel)
                    fuel_logs = fuel_result.scalars().all()
                    
                    if fuel_logs and len(fuel_logs) > 1:
                        start_level = fuel_logs[0].filtered_level
                        end_level = fuel_logs[-1].filtered_level
                        
                        # We must account for legitimate refuels during the trip
                        stmt_tx = (
                            select(FuelTransaction)
                            .where(
                                and_(
                                    FuelTransaction.vehicle_id == trip.vehicle_id,
                                    FuelTransaction.company_id == trip.company_id,
                                    FuelTransaction.transaction_type == FuelTransactionType.FILL,
                                    FuelTransaction.timestamp >= trip.actual_start_time,
                                    FuelTransaction.timestamp <= trip.actual_end_time
                                )
                            )
                        )
                        tx_result = await self.db.execute(stmt_tx)
                        refuels = tx_result.scalars().all()
                        total_refuel = sum(t.amount_liters for t in refuels)
                        
                        # Consumed = Start - End + Added
                        consumed = start_level - end_level + total_refuel
                        
                        if consumed > 0:
                            trip.actual_fuel_liters = consumed
                        else:
                            if trip.actual_fuel_liters is None:
                                trip.actual_fuel_liters = None
                    else:
                        # Fallback: check if FuelTransactions were recorded for this vehicle during trip
                        stmt_tx = (
                            select(FuelTransaction)
                            .where(
                                and_(
                                    FuelTransaction.vehicle_id == trip.vehicle_id,
                                    FuelTransaction.company_id == trip.company_id,
                                    FuelTransaction.transaction_type == FuelTransactionType.FILL,
                                    FuelTransaction.timestamp >= trip.actual_start_time,
                                    FuelTransaction.timestamp <= trip.actual_end_time
                                )
                            )
                        )
                        tx_result = await self.db.execute(stmt_tx)
                        refuels = tx_result.scalars().all()
                        total_refuel = sum(t.amount_liters for t in refuels if getattr(t, "amount_liters", None))
                        if total_refuel > 0:
                            trip.actual_fuel_liters = total_refuel
                        else:
                            if trip.actual_fuel_liters is None:
                                trip.actual_fuel_liters = None
                except Exception as e:
                    logger.error(f"Fuel aggregation failed for trip {trip_id}: {e}")
            else:
                logger.info(f"Trip {trip_id} actual_fuel_liters already established. Telemetry frozen.")

        await self.db.commit()
