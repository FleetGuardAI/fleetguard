"""
FleetGuard — Operations Engine Schemas
Data models and response structures for the Operations Intelligence Engine.
"""

from typing import List, Optional
from pydantic import BaseModel, Field


class FleetMetrics(BaseModel):
    total_vehicles: int = Field(0, description="Total registered vehicles")
    active_vehicles: int = Field(0, description="Currently active vehicles")
    vehicles_on_trip: int = Field(0, description="Vehicles currently running on a trip")
    idle_vehicles: int = Field(0, description="Active vehicles not currently on trip")
    utilization_percentage: float = Field(0.0, description="Percentage of fleet currently utilized")


class TripMetrics(BaseModel):
    total: int = Field(0, description="Total recorded trips")
    ongoing: int = Field(0, description="Trips currently in progress")
    completed: int = Field(0, description="Successfully delivered trips")
    delayed: int = Field(0, description="Ongoing trips exceeding planned arrival schedule")
    completion_rate: float = Field(0.0, description="Percentage of trips successfully completed")


class DriverMetrics(BaseModel):
    total: int = Field(0, description="Total registered drivers")
    active: int = Field(0, description="Active status drivers")
    assigned: int = Field(0, description="Drivers currently assigned to active trips")
    unassigned: int = Field(0, description="Active drivers available for dispatch")


class FinancialMetrics(BaseModel):
    revenue: float = Field(0.0, description="Total freight/trip revenue")
    expenses: float = Field(0.0, description="Total approved operational expenses")
    fuel_expenses: float = Field(0.0, description="Fuel-specific operational expenditure")
    maintenance_expenses: float = Field(0.0, description="Maintenance operational expenditure")
    net_profit: float = Field(0.0, description="Net operational profit (Revenue - Expenses)")
    profit_margin: float = Field(0.0, description="Net profit margin percentage")


class MaintenanceMetrics(BaseModel):
    pending: int = Field(0, description="Maintenance events scheduled or in progress")
    overdue: int = Field(0, description="Scheduled maintenance past due date")


class TelemetryCoverageMetrics(BaseModel):
    total_vehicles: int = Field(0, description="Total registered vehicles")
    gps_connected: int = Field(0, description="Vehicles with live hardware or GPS provider feeds")
    driver_app_tracked: int = Field(0, description="Vehicles tracked via active driver companion app")
    manual_tracked: int = Field(0, description="Vehicles with manual location reports")
    untracked: int = Field(0, description="Vehicles with no telemetry hardware or device")
    stale: int = Field(0, description="Vehicles whose last location update exceeds threshold")
    coverage_percentage: float = Field(0.0, description="Percentage of fleet with active tracking")


class OperationalAlert(BaseModel):
    id: str
    severity: str = Field(..., description="critical, high, medium, info")
    category: str = Field(..., description="fleet, trip, financial, fuel, maintenance, driver")
    title: str
    message: str
    timestamp: Optional[str] = None
    action_label: Optional[str] = None
    action_link: Optional[str] = None


class InsightCard(BaseModel):
    id: str
    type: str = Field(..., description="revenue, cashflow, efficiency, performance, maintenance, payment, fleet, default")
    title: str
    primaryValue: str
    secondaryValue: str
    trend: str = ""
    status: str = Field("Healthy", description="Healthy, Attention, Critical")
    description: str = ""


class OperationsEngineData(BaseModel):
    fleet: FleetMetrics
    trips: TripMetrics
    drivers: DriverMetrics
    financials: FinancialMetrics
    maintenance: MaintenanceMetrics
    telemetry: TelemetryCoverageMetrics = Field(default_factory=TelemetryCoverageMetrics)
    alerts: List[OperationalAlert] = []
    insights: List[InsightCard] = []
    generated_at: str


class OperationsEngineResponse(BaseModel):
    success: bool = True
    data: OperationsEngineData
    insights: List[InsightCard] = []
