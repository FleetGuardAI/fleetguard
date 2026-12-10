"""
FleetGuard — Preventive Maintenance Engine
Evaluates vehicle service intervals (KM and calendar days) across both
Vehicle defaults and MaintenanceSchedule rules without emitting false alerts
when odometer/date baselines are absent.
"""

from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.vehicle_domain import Vehicle
from models.maintenance_domain import MaintenanceSchedule
from models.notification import Notification, NotificationCategory


class MaintenanceDueService:
    def __init__(self, db: AsyncSession):
        self.db = db

    @staticmethod
    def evaluate_schedule_status(schedule: MaintenanceSchedule, vehicle: Vehicle) -> str:
        """Evaluate due status for an explicit MaintenanceSchedule row."""
        if not schedule.is_active:
            return "NOT_DUE"

        now = datetime.now(timezone.utc)
        has_overdue = False
        has_due_soon = False

        # Odometer evaluation ONLY when we have both a valid positive vehicle odometer & next_due_odometer
        current_odo = vehicle.current_odometer
        if (
            current_odo is not None
            and current_odo > 0
            and schedule.interval_km is not None
            and schedule.interval_km > 0
        ):
            next_odo = schedule.next_due_odometer
            if next_odo is None and schedule.last_performed_odometer is not None:
                next_odo = schedule.last_performed_odometer + schedule.interval_km
            if next_odo is not None:
                remaining_km = next_odo - current_odo
                if remaining_km <= 0:
                    has_overdue = True
                elif remaining_km <= (schedule.reminder_km_before or 500.0):
                    has_due_soon = True

        # Date evaluation
        if schedule.interval_days is not None and schedule.interval_days > 0:
            next_date = schedule.next_due_date
            if next_date is None and schedule.last_performed_date is not None:
                base_dt = schedule.last_performed_date
                if base_dt.tzinfo is None:
                    base_dt = base_dt.replace(tzinfo=timezone.utc)
                next_date = base_dt + timedelta(days=schedule.interval_days)
            if next_date is not None:
                if next_date.tzinfo is None:
                    next_date = next_date.replace(tzinfo=timezone.utc)
                remaining_days = (next_date - now).days
                if remaining_days <= 0:
                    has_overdue = True
                elif remaining_days <= (schedule.reminder_days_before or 7):
                    has_due_soon = True

        if has_overdue:
            return "OVERDUE"
        if has_due_soon:
            return "DUE_SOON"
        return "NOT_DUE"

    @staticmethod
    def evaluate_vehicle(vehicle: Vehicle) -> str:
        """
        Evaluate maintenance due status on a vehicle's own interval configuration.
        IMPORTANT: Does not emit false alerts if odometer/interval baselines are missing.
        """
        statuses: List[str] = []

        # Odometer Check (requires valid positive odometer + last_service_odometer + interval)
        if (
            vehicle.maintenance_interval_km is not None
            and vehicle.maintenance_interval_km > 0
            and vehicle.current_odometer is not None
            and vehicle.current_odometer > 0
            and vehicle.last_service_odometer is not None
        ):
            km_since = vehicle.current_odometer - vehicle.last_service_odometer
            ratio = km_since / vehicle.maintenance_interval_km
            if ratio >= 1.1:
                statuses.append("OVERDUE")
            elif ratio >= 1.0:
                statuses.append("DUE")
            elif ratio >= 0.9:
                statuses.append("DUE_SOON")
            else:
                statuses.append("NOT_DUE")

        # Date Check (requires interval_days AND last_service_date)
        if (
            vehicle.maintenance_interval_days is not None
            and vehicle.maintenance_interval_days > 0
            and vehicle.last_service_date is not None
        ):
            last_dt = vehicle.last_service_date
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            days_since = (datetime.now(timezone.utc) - last_dt).days
            ratio = days_since / vehicle.maintenance_interval_days
            if ratio >= 1.1:
                statuses.append("OVERDUE")
            elif ratio >= 1.0:
                statuses.append("DUE")
            elif ratio >= 0.9:
                statuses.append("DUE_SOON")
            else:
                statuses.append("NOT_DUE")

        if not statuses:
            return "UNKNOWN"
        if "OVERDUE" in statuses:
            return "OVERDUE"
        if "DUE" in statuses:
            return "DUE"
        if "DUE_SOON" in statuses:
            return "DUE_SOON"
        return "NOT_DUE"

    async def sweep_maintenance_status(self, company_id: Optional[int] = None) -> Dict[str, int]:
        """
        Evaluate all active vehicles and MaintenanceSchedule rules, update Vehicle.maintenance_status,
        and dispatch deduplicated notifications when transitions to DUE_SOON/DUE/OVERDUE occur.
        """
        v_stmt = select(Vehicle)
        if company_id is not None:
            v_stmt = v_stmt.where(Vehicle.company_id == company_id)
        vehicles = list((await self.db.execute(v_stmt)).scalars().all())

        # Fetch active schedules grouped by vehicle
        s_stmt = select(MaintenanceSchedule).where(MaintenanceSchedule.is_active == True)
        if company_id is not None:
            s_stmt = s_stmt.where(MaintenanceSchedule.company_id == company_id)
        schedules = list((await self.db.execute(s_stmt)).scalars().all())
        sched_by_vehicle: Dict[int, List[MaintenanceSchedule]] = {}
        for sched in schedules:
            sched_by_vehicle.setdefault(sched.vehicle_id, []).append(sched)

        severity_order = {"NOT_DUE": 0, "DUE_SOON": 1, "DUE": 2, "OVERDUE": 3}
        summary = {"evaluated": len(vehicles), "overdue": 0, "due_soon": 0, "updated": 0}

        for vehicle in vehicles:
            best_status = self.evaluate_vehicle(vehicle)
            for sched in sched_by_vehicle.get(vehicle.id, []):
                sched_status = self.evaluate_schedule_status(sched, vehicle)
                if severity_order.get(sched_status, 0) > severity_order.get(best_status, 0):
                    best_status = sched_status

            if best_status == "OVERDUE":
                summary["overdue"] += 1
            elif best_status in ("DUE", "DUE_SOON"):
                summary["due_soon"] += 1

            old_status = vehicle.maintenance_status
            if old_status != best_status:
                vehicle.maintenance_status = best_status
                self.db.add(vehicle)
                summary["updated"] += 1

                if best_status in ("DUE_SOON", "DUE", "OVERDUE"):
                    from services.realtime_sync import emit_realtime_notification
                    await emit_realtime_notification(
                        self.db,
                        company_id=vehicle.company_id,
                        category=NotificationCategory.VEHICLE,
                        title=f"Maintenance {best_status.replace('_', ' ')}: {vehicle.registration_number}",
                        description=(
                            f"Vehicle {vehicle.registration_number} preventive maintenance status changed "
                            f"from {old_status} to {best_status}."
                        ),
                        event_type="maintenance_due_alert",
                        payload={
                            "vehicle_id": vehicle.id,
                            "registration_number": vehicle.registration_number,
                            "status": best_status,
                        },
                        reference_type="vehicle",
                        reference_id=str(vehicle.id),
                        action_url="/dashboard/maintenance",
                    )

        await self.db.commit()
        return summary
