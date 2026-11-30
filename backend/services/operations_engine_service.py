"""
FleetGuard — Operations Engine Service
Computes real-time multi-tenant operational intelligence across vehicles, trips,
drivers, expenses, fuel transactions, telematics, and maintenance.
"""

from datetime import datetime, timezone
import logging
from sqlalchemy import select, func, and_
from sqlalchemy.ext.asyncio import AsyncSession

from models.vehicle_domain import Vehicle
from models.trip_domain import Trip
from models.driver_domain import Driver
from models.expense_domain import Expense
from models.fuel_domain import FuelTransaction
from models.fuel_log import FuelLog
from models.maintenance_domain import MaintenanceRecord
from models.ticket import Ticket, TicketStatus
from schemas.operations_engine import (
    FleetMetrics, TripMetrics, DriverMetrics, FinancialMetrics,
    MaintenanceMetrics, OperationalAlert, InsightCard,
    OperationsEngineData, OperationsEngineResponse
)

logger = logging.getLogger("fleetguard.services.operations_engine")


class OperationsEngineService:
    @staticmethod
    async def get_operations_engine_data(db: AsyncSession, company_id: int) -> OperationsEngineData:
        """
        Aggregate live operational intelligence for the specified company.
        Strictly enforces tenant isolation: all queries filter by company_id.
        """
        now_utc = datetime.now(timezone.utc)
        generated_at = now_utc.isoformat()

        if not company_id:
            return OperationsEngineData(
                fleet=FleetMetrics(),
                trips=TripMetrics(),
                drivers=DriverMetrics(),
                financials=FinancialMetrics(),
                maintenance=MaintenanceMetrics(),
                alerts=[],
                insights=[],
                generated_at=generated_at
            )

        # -------------------------------------------------------------
        # 1. FLEET METRICS
        # -------------------------------------------------------------
        vehicle_stmt = select(Vehicle.id, Vehicle.status).where(Vehicle.company_id == company_id)
        vehicle_res = await db.execute(vehicle_stmt)
        vehicle_rows = vehicle_res.all()

        total_vehicles = len(vehicle_rows)
        active_vehicles = 0
        for v in vehicle_rows:
            st = str(v.status).upper() if v.status else ""
            if "ACTIVE" in st:
                active_vehicles += 1

        # -------------------------------------------------------------
        # 2. TRIP METRICS
        # -------------------------------------------------------------
        trip_stmt = select(
            Trip.id, Trip.status, Trip.vehicle_id, Trip.driver_id,
            Trip.revenue, Trip.planned_end_time, Trip.actual_end_time
        ).where(Trip.company_id == company_id)
        trip_res = await db.execute(trip_stmt)
        trip_rows = trip_res.all()

        total_trips = len(trip_rows)
        ongoing_trips = 0
        completed_trips = 0
        delayed_trips = 0
        trip_revenue = 0.0
        vehicles_on_trip = set()
        drivers_assigned = set()

        for t in trip_rows:
            st = str(t.status).upper() if t.status else ""
            is_ongoing = "IN_PROGRESS" in st or "STARTED" in st or "DISPATCHED" in st
            is_completed = "COMPLETED" in st
            
            if is_ongoing:
                ongoing_trips += 1
                if t.vehicle_id is not None:
                    vehicles_on_trip.add(t.vehicle_id)
                if t.driver_id is not None:
                    drivers_assigned.add(t.driver_id)
                if t.planned_end_time:
                    pet = t.planned_end_time
                    if pet.tzinfo is None:
                        pet = pet.replace(tzinfo=timezone.utc)
                    if pet < now_utc:
                        delayed_trips += 1
            elif is_completed:
                completed_trips += 1
                if t.revenue and t.revenue > 0:
                    trip_revenue += float(t.revenue)

            # Include revenue recorded on non-cancelled trips
            if not is_completed and t.revenue and t.revenue > 0 and "CANCEL" not in st:
                trip_revenue += float(t.revenue)

        utilization_pct = round((len(vehicles_on_trip) / total_vehicles * 100), 1) if total_vehicles > 0 else 0.0
        idle_vehicles = max(0, active_vehicles - len(vehicles_on_trip))
        completion_rate = round((completed_trips / total_trips * 100), 1) if total_trips > 0 else 0.0

        # -------------------------------------------------------------
        # 3. DRIVER METRICS
        # -------------------------------------------------------------
        driver_stmt = select(Driver.id, Driver.status).where(Driver.company_id == company_id)
        driver_res = await db.execute(driver_stmt)
        driver_rows = driver_res.all()

        total_drivers = len(driver_rows)
        active_drivers = 0
        for d in driver_rows:
            dst = str(d.status).upper() if d.status else ""
            if "ACTIVE" in dst:
                active_drivers += 1

        assigned_drivers_count = len(drivers_assigned)
        unassigned_drivers_count = max(0, active_drivers - assigned_drivers_count)

        # -------------------------------------------------------------
        # 4. FINANCIAL METRICS (Expenses & Fuel Transactions)
        # -------------------------------------------------------------
        expense_stmt = select(Expense.category, Expense.status, Expense.amount).where(Expense.company_id == company_id)
        expense_res = await db.execute(expense_stmt)
        expense_rows = expense_res.all()

        total_expenses = 0.0
        fuel_expenses = 0.0
        maintenance_expenses = 0.0
        pending_expenses = 0.0

        for exp in expense_rows:
            cat = str(exp.category).upper() if exp.category else ""
            st = str(exp.status).upper() if exp.status else ""
            amt = float(exp.amount or 0.0)

            if "APPROVED" in st or "RECORDED" in st:
                total_expenses += amt
                if "FUEL" in cat:
                    fuel_expenses += amt
                elif "MAINTENANCE" in cat or "TYRE" in cat:
                    maintenance_expenses += amt
            elif "PENDING" in st:
                pending_expenses += amt

        # Also incorporate manual FuelTransaction records if present
        fuel_tx_stmt = select(func.coalesce(func.sum(FuelTransaction.total_cost), 0.0)).where(FuelTransaction.company_id == company_id)
        fuel_tx_res = await db.execute(fuel_tx_stmt)
        manual_fuel_cost = float(fuel_tx_res.scalar() or 0.0)

        if manual_fuel_cost > 0 and fuel_expenses == 0:
            fuel_expenses = manual_fuel_cost
            total_expenses += manual_fuel_cost

        net_profit = trip_revenue - total_expenses
        profit_margin = round((net_profit / trip_revenue * 100), 1) if trip_revenue > 0 else 0.0

        # -------------------------------------------------------------
        # 5. MAINTENANCE METRICS
        # -------------------------------------------------------------
        maint_stmt = select(MaintenanceRecord.status, MaintenanceRecord.scheduled_date, MaintenanceRecord.cost).where(
            MaintenanceRecord.company_id == company_id
        )
        maint_res = await db.execute(maint_stmt)
        maint_rows = maint_res.all()

        pending_maintenance = 0
        overdue_maintenance = 0
        for m in maint_rows:
            st = str(m.status).upper() if m.status else ""
            if "COMPLETED" not in st and "CANCELLED" not in st:
                pending_maintenance += 1
                if m.scheduled_date:
                    sd = m.scheduled_date
                    if sd.tzinfo is None:
                        sd = sd.replace(tzinfo=timezone.utc)
                    if sd < now_utc:
                        overdue_maintenance += 1

        # -------------------------------------------------------------
        # 6. OPERATIONAL ALERTS & CHECKS
        # -------------------------------------------------------------
        alerts: list[OperationalAlert] = []

        # Check for Fuel Theft / Siphon events
        theft_stmt = (
            select(func.count(FuelLog.id))
            .join(Vehicle, FuelLog.vehicle_id == Vehicle.id)
            .where(
                Vehicle.company_id == company_id,
                FuelLog.is_theft_alert == True  # noqa: E712
            )
        )
        theft_res = await db.execute(theft_stmt)
        theft_count = theft_res.scalar() or 0

        # Check for Pending Ticket Approvals
        ticket_stmt = (
            select(
                func.count(Ticket.id).label("count"),
                func.coalesce(func.sum(Ticket.amount), 0.0).label("amount")
            )
            .join(Driver, Ticket.driver_id == Driver.id)
            .where(
                Driver.company_id == company_id,
                Ticket.status == TicketStatus.PENDING
            )
        )
        ticket_res = await db.execute(ticket_stmt)
        tk_row = ticket_res.one()
        pending_tickets_count = tk_row.count or 0
        pending_tickets_amount = float(tk_row.amount or 0.0)

        # Generate contextual alerts based on actual data
        if delayed_trips > 0:
            alerts.append(OperationalAlert(
                id="alert_delayed_trips",
                severity="critical",
                category="trip",
                title="Delayed Trips Alert",
                message=f"{delayed_trips} trip(s) currently exceed estimated arrival schedules.",
                timestamp=generated_at,
                action_label="View Trips",
                action_link="/dashboard/trips"
            ))

        if overdue_maintenance > 0:
            alerts.append(OperationalAlert(
                id="alert_overdue_maint",
                severity="high",
                category="maintenance",
                title="Overdue Vehicle Service",
                message=f"{overdue_maintenance} vehicle service task(s) are past their scheduled date.",
                timestamp=generated_at,
                action_label="View Maintenance",
                action_link="/dashboard/maintenance"
            ))

        if theft_count > 0:
            alerts.append(OperationalAlert(
                id="alert_fuel_theft",
                severity="critical",
                category="fuel",
                title="Fuel Theft Alarms Flagged",
                message=f"{theft_count} anomalous stationary siphons detected by fuel sensors.",
                timestamp=generated_at,
                action_label="View Fuel Monitor",
                action_link="/dashboard/fuel"
            ))

        if pending_tickets_count > 0:
            alerts.append(OperationalAlert(
                id="alert_pending_tickets",
                severity="medium",
                category="financial",
                title="Pending Expense Approvals",
                message=f"{pending_tickets_count} ticket claims awaiting authorization (₹{pending_tickets_amount:,.0f}).",
                timestamp=generated_at,
                action_label="Review Claims",
                action_link="/dashboard/expenses"
            ))

        if total_vehicles > 3 and utilization_pct < 25.0:
            alerts.append(OperationalAlert(
                id="alert_low_utilization",
                severity="medium",
                category="fleet",
                title="Low Fleet Utilization",
                message=f"Only {utilization_pct:.1f}% of vehicles are dispatched ({idle_vehicles} idle trucks).",
                timestamp=generated_at,
                action_label="Dispatch Fleet",
                action_link="/dashboard/trips"
            ))

        # -------------------------------------------------------------
        # 7. STRUCTURED INSIGHT CARDS
        # -------------------------------------------------------------
        insights: list[InsightCard] = []

        # Fleet Utilization Card
        insights.append(InsightCard(
            id="fleet_utilization",
            type="efficiency",
            title="Fleet Utilization",
            primaryValue=f"{utilization_pct:.1f}%",
            secondaryValue=f"{len(vehicles_on_trip)} of {total_vehicles} vehicles active on trips" if total_vehicles > 0 else "No registered vehicles",
            trend=f"{idle_vehicles} idle" if total_vehicles > 0 else "",
            status="Healthy" if utilization_pct >= 40 else "Attention" if total_vehicles > 0 else "Ready",
            description="Active Fleet Deployment"
        ))

        # Trip Velocity & Execution Card
        insights.append(InsightCard(
            id="trip_execution",
            type="performance",
            title="Trip Execution",
            primaryValue=f"{ongoing_trips} Ongoing" if ongoing_trips > 0 else f"{completed_trips} Delivered",
            secondaryValue=f"{completed_trips} completed ({completion_rate:.0f}% rate)" if total_trips > 0 else "No trip dispatches logged",
            trend=f"{delayed_trips} delayed" if delayed_trips > 0 else ("On schedule" if ongoing_trips > 0 else ""),
            status="Critical" if delayed_trips > 0 else "Healthy" if total_trips > 0 else "Ready",
            description="Live Logistics Operations"
        ))

        # Revenue & Margins Card
        insights.append(InsightCard(
            id="financial_margin",
            type="revenue",
            title="Revenue & Margins",
            primaryValue=f"₹{net_profit:,.0f}" if (trip_revenue > 0 or total_expenses > 0) else "₹0",
            secondaryValue=f"Revenue ₹{trip_revenue:,.0f} · Exp ₹{total_expenses:,.0f}" if (trip_revenue > 0 or total_expenses > 0) else "Financial activity pending",
            trend=f"{profit_margin:+.1f}% margin" if trip_revenue > 0 else "",
            status="Healthy" if net_profit >= 0 else "Critical",
            description="Net Operational Profit"
        ))

        # Fuel Intelligence Card
        insights.append(InsightCard(
            id="fuel_intelligence",
            type="efficiency",
            title="Fuel Expenditure",
            primaryValue=f"₹{fuel_expenses:,.0f}" if fuel_expenses > 0 else "₹0",
            secondaryValue=f"{theft_count} theft alarms flagged" if theft_count > 0 else ("Stationary siphon check normal" if fuel_expenses > 0 else "No fuel logging yet"),
            trend="Theft Risk" if theft_count > 0 else ("Normal" if fuel_expenses > 0 else ""),
            status="Critical" if theft_count > 0 else "Healthy",
            description="Fuel & Telematics Consumption"
        ))

        # Driver Readiness Card
        insights.append(InsightCard(
            id="driver_readiness",
            type="performance",
            title="Driver Readiness",
            primaryValue=f"{active_drivers} Active Drivers" if active_drivers > 0 else "0 Drivers",
            secondaryValue=f"{assigned_drivers_count} assigned · {unassigned_drivers_count} standby" if total_drivers > 0 else "No drivers registered",
            trend=f"{total_drivers} total",
            status="Healthy" if active_drivers > 0 else "Attention" if total_drivers > 0 else "Ready",
            description="Driver Fleet Workforce"
        ))

        # Maintenance Health Card
        insights.append(InsightCard(
            id="maintenance_risk",
            type="maintenance",
            title="Maintenance Health",
            primaryValue=f"{pending_maintenance} Scheduled" if pending_maintenance > 0 else "Up to date",
            secondaryValue=f"{overdue_maintenance} overdue inspections" if overdue_maintenance > 0 else "All vehicle service up to date",
            trend="Overdue" if overdue_maintenance > 0 else "Protected",
            status="Critical" if overdue_maintenance > 0 else "Attention" if pending_maintenance > 0 else "Healthy",
            description="Preventive Fleet Maintenance"
        ))

        return OperationsEngineData(
            fleet=FleetMetrics(
                total_vehicles=total_vehicles,
                active_vehicles=active_vehicles,
                vehicles_on_trip=len(vehicles_on_trip),
                idle_vehicles=idle_vehicles,
                utilization_percentage=utilization_pct
            ),
            trips=TripMetrics(
                total=total_trips,
                ongoing=ongoing_trips,
                completed=completed_trips,
                delayed=delayed_trips,
                completion_rate=completion_rate
            ),
            drivers=DriverMetrics(
                total=total_drivers,
                active=active_drivers,
                assigned=assigned_drivers_count,
                unassigned=unassigned_drivers_count
            ),
            financials=FinancialMetrics(
                revenue=trip_revenue,
                expenses=total_expenses,
                fuel_expenses=fuel_expenses,
                maintenance_expenses=maintenance_expenses,
                net_profit=net_profit,
                profit_margin=profit_margin
            ),
            maintenance=MaintenanceMetrics(
                pending=pending_maintenance,
                overdue=overdue_maintenance
            ),
            alerts=alerts,
            insights=insights,
            generated_at=generated_at
        )
