"""
FleetGuard — Maintenance Domain Pydantic Schemas
Defines value objects, request contracts, and response models for Maintenance,
Preventive Schedules, Spare Parts Inventory, and Breakdown Tickets.
"""

from datetime import datetime
from typing import Optional, List, Dict, Any
import uuid

from pydantic import BaseModel, Field

from models.maintenance_domain import (
    MaintenanceStatus,
    MaintenanceCategory,
    TaskType,
    TaskStatus,
)


SERVICE_TYPES: List[Dict[str, str]] = [
    {"code": "PREVENTIVE_SERVICE", "label": "Preventive Service (PM)", "category": "PREVENTIVE"},
    {"code": "OIL_AND_FILTER_CHANGE", "label": "Oil & Filter Change", "category": "PREVENTIVE"},
    {"code": "BRAKE_SERVICE", "label": "Brake System Service", "category": "CORRECTIVE"},
    {"code": "TYRE_SERVICE", "label": "Tyre Replacement / Alignment", "category": "CORRECTIVE"},
    {"code": "ENGINE_REPAIR", "label": "Engine Overhaul / Repair", "category": "CORRECTIVE"},
    {"code": "ELECTRICAL_REPAIR", "label": "Electrical & Battery", "category": "CORRECTIVE"},
    {"code": "TRANSMISSION_SERVICE", "label": "Clutch & Transmission", "category": "CORRECTIVE"},
    {"code": "SUSPENSION_AND_AXLE", "label": "Suspension, Steering & Axle", "category": "CORRECTIVE"},
    {"code": "BODY_AND_CHASSIS", "label": "Body, Cabin & Chassis", "category": "CORRECTIVE"},
    {"code": "STATUTORY_INSPECTION", "label": "RTO / Fitness Inspection", "category": "INSPECTION"},
    {"code": "EMERGENCY_BREAKDOWN", "label": "Roadside Breakdown Recovery", "category": "EMERGENCY"},
]


# ===========================================================================
# Read Models — Maintenance Core
# ===========================================================================

class MaintenanceTaskResponse(BaseModel):
    id: int
    task_type: TaskType
    description: str
    status: TaskStatus
    notes: Optional[str] = None
    performed_at: Optional[datetime] = None
    origin_type: Optional[str] = None
    origin_id: Optional[str] = None

    model_config = {"from_attributes": True}


class MaintenancePartResponse(BaseModel):
    id: int
    spare_part_id: Optional[int] = None
    stock_deducted: bool = False
    name: str
    part_number: Optional[str] = None
    quantity: int
    unit_cost: float
    total_cost: float

    model_config = {"from_attributes": True}


class MaintenanceLabourResponse(BaseModel):
    id: int
    description: str
    hours: float
    hourly_rate: float
    total_cost: float

    model_config = {"from_attributes": True}


class MaintenanceDocumentResponse(BaseModel):
    id: int
    document_id: uuid.UUID
    document_name: Optional[str] = None
    mime_type: Optional[str] = None
    signed_url: Optional[str] = None

    model_config = {"from_attributes": True}


class MaintenanceRecordResponse(BaseModel):
    id: int
    business_id: str
    status: MaintenanceStatus
    category: MaintenanceCategory
    service_type: Optional[str] = None
    priority: str = "MEDIUM"

    company_id: int
    vehicle_id: Optional[int] = None
    vehicle_plate: Optional[str] = None
    driver_id: Optional[int] = None
    driver_name: Optional[str] = None
    trip_id: Optional[int] = None
    expense_id: Optional[int] = None
    vendor_id: Optional[int] = None
    vendor_name: Optional[str] = None
    breakdown_ticket_id: Optional[int] = None

    invoice_number: Optional[str] = None
    description: Optional[str] = None
    notes: Optional[str] = None
    odometer: Optional[float] = None
    cost: Optional[float] = 0.0
    parts_cost: float = 0.0
    labour_cost: float = 0.0
    other_cost: float = 0.0

    workshop: Optional[str] = None
    service_provider: Optional[str] = None

    scheduled_date: Optional[datetime] = None
    started_date: Optional[datetime] = None
    completed_date: Optional[datetime] = None
    downtime_hours: Optional[float] = None
    next_service_due_km: Optional[float] = None
    next_service_due_date: Optional[datetime] = None

    tasks: List[MaintenanceTaskResponse] = []
    parts: List[MaintenancePartResponse] = []
    labour: List[MaintenanceLabourResponse] = []
    documents: List[MaintenanceDocumentResponse] = []

    origin_type: Optional[str] = None
    origin_id: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


# ===========================================================================
# Value Objects / Commands
# ===========================================================================

class MaintenanceCreated(BaseModel):
    business_id: str
    category: Optional[MaintenanceCategory] = None
    vehicle_id: Optional[int] = None
    workshop: Optional[str] = None
    service_provider: Optional[str] = None


class MaintenanceScheduled(BaseModel):
    scheduled_date: datetime
    workshop: Optional[str] = None
    service_provider: Optional[str] = None


class MaintenanceStarted(BaseModel):
    pass


class MaintenanceCompleted(BaseModel):
    completed_date: datetime


class MaintenanceCancelled(BaseModel):
    pass


class MaintenanceTaskAdded(BaseModel):
    task_type: TaskType
    description: str
    notes: Optional[str] = None


class MaintenanceTaskCompleted(BaseModel):
    task_id: int
    status: TaskStatus
    performed_at: datetime
    notes: Optional[str] = None


class MaintenanceTaskCreate(BaseModel):
    task_type: TaskType = TaskType.GENERAL_INSPECTION
    description: str = Field(..., min_length=1, max_length=500)
    status: TaskStatus = TaskStatus.PENDING
    notes: Optional[str] = None


class MaintenanceTaskUpdate(BaseModel):
    task_type: Optional[TaskType] = None
    description: Optional[str] = Field(None, min_length=1, max_length=500)
    status: Optional[TaskStatus] = None
    notes: Optional[str] = None
    performed_at: Optional[datetime] = None


class MaintenanceCreateRequest(BaseModel):
    vehicle_id: Optional[int] = None
    driver_id: Optional[int] = None
    trip_id: Optional[int] = None
    vendor_id: Optional[int] = None
    breakdown_ticket_id: Optional[int] = None
    category: MaintenanceCategory = MaintenanceCategory.PREVENTIVE
    service_type: Optional[str] = "PREVENTIVE_SERVICE"
    priority: str = "MEDIUM"
    status: MaintenanceStatus = MaintenanceStatus.SCHEDULED
    scheduled_date: Optional[datetime] = None
    started_date: Optional[datetime] = None
    completed_date: Optional[datetime] = None
    downtime_hours: Optional[float] = Field(None, ge=0)
    next_service_due_km: Optional[float] = Field(None, ge=0)
    next_service_due_date: Optional[datetime] = None
    workshop: Optional[str] = None
    service_provider: Optional[str] = None
    invoice_number: Optional[str] = None
    description: Optional[str] = None
    notes: Optional[str] = None
    odometer: Optional[float] = Field(None, ge=0)
    cost: Optional[float] = Field(None, ge=0, description="Total cost if directly specified")
    other_cost: Optional[float] = Field(0.0, ge=0, description="Miscellaneous cost")
    tasks: Optional[List[MaintenanceTaskCreate]] = None


class MaintenanceUpdateRequest(BaseModel):
    driver_id: Optional[int] = None
    trip_id: Optional[int] = None
    vendor_id: Optional[int] = None
    category: Optional[MaintenanceCategory] = None
    service_type: Optional[str] = None
    priority: Optional[str] = None
    status: Optional[MaintenanceStatus] = None
    scheduled_date: Optional[datetime] = None
    started_date: Optional[datetime] = None
    completed_date: Optional[datetime] = None
    downtime_hours: Optional[float] = Field(None, ge=0)
    next_service_due_km: Optional[float] = Field(None, ge=0)
    next_service_due_date: Optional[datetime] = None
    cost: Optional[float] = Field(None, ge=0, description="Cost must be non-negative")
    other_cost: Optional[float] = Field(None, ge=0, description="Other cost must be non-negative")
    odometer: Optional[float] = Field(None, ge=0)
    description: Optional[str] = None
    notes: Optional[str] = None
    workshop: Optional[str] = None
    service_provider: Optional[str] = None
    invoice_number: Optional[str] = None


class MaintenanceCompleteRequest(BaseModel):
    completed_date: Optional[datetime] = None
    odometer: Optional[float] = Field(None, ge=0)
    downtime_hours: Optional[float] = Field(None, ge=0)
    next_service_due_km: Optional[float] = Field(None, ge=0)
    next_service_due_date: Optional[datetime] = None
    invoice_number: Optional[str] = None
    notes: Optional[str] = None
    other_cost: Optional[float] = Field(None, ge=0)
    deduct_inventory: bool = True


class MaintenancePartCreate(BaseModel):
    spare_part_id: Optional[int] = None
    name: Optional[str] = None
    part_number: Optional[str] = None
    quantity: int = Field(1, ge=1)
    unit_cost: Optional[float] = Field(None, ge=0)
    deduct_stock: bool = True


class MaintenancePartUpdate(BaseModel):
    name: Optional[str] = None
    part_number: Optional[str] = None
    quantity: Optional[int] = Field(None, ge=1)
    unit_cost: Optional[float] = Field(None, ge=0)


class MaintenanceLabourCreate(BaseModel):
    description: str
    hours: float = Field(1.0, gt=0)
    hourly_rate: float = Field(0.0, ge=0)


class MaintenanceLabourUpdate(BaseModel):
    description: Optional[str] = None
    hours: Optional[float] = Field(None, gt=0)
    hourly_rate: Optional[float] = Field(None, ge=0)


class MaintenanceDocumentCreate(BaseModel):
    document_id: uuid.UUID


# ===========================================================================
# Spare Parts Inventory
# ===========================================================================

class SparePartCreate(BaseModel):
    sku: str = Field(..., min_length=1, max_length=100)
    name: str = Field(..., min_length=1, max_length=255)
    category: str = "GENERAL"
    unit: str = "PCS"
    current_stock: float = Field(0.0, ge=0)
    reorder_level: float = Field(5.0, ge=0)
    min_stock: float = Field(2.0, ge=0)
    unit_cost: float = Field(0.0, ge=0)
    supplier_name: Optional[str] = None
    vendor_id: Optional[int] = None
    warehouse_location: Optional[str] = None
    compatible_models: Optional[List[str]] = None
    notes: Optional[str] = None


class SparePartUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    unit: Optional[str] = None
    reorder_level: Optional[float] = Field(None, ge=0)
    min_stock: Optional[float] = Field(None, ge=0)
    unit_cost: Optional[float] = Field(None, ge=0)
    supplier_name: Optional[str] = None
    vendor_id: Optional[int] = None
    warehouse_location: Optional[str] = None
    compatible_models: Optional[List[str]] = None
    notes: Optional[str] = None
    is_active: Optional[bool] = None


class SparePartStockOperation(BaseModel):
    operation: str = Field(..., description="PURCHASE, RECEIVE, ISSUE, RETURN, ADJUSTMENT, TRANSFER")
    quantity: float = Field(..., gt=0, description="Positive quantity (or absolute delta for ADJUSTMENT)")
    direction: Optional[str] = Field(None, description="For ADJUSTMENT: ADD or DEDUCT")
    unit_cost: Optional[float] = Field(None, ge=0)
    vehicle_id: Optional[int] = None
    maintenance_record_id: Optional[int] = None
    notes: Optional[str] = None


class SparePartResponse(BaseModel):
    id: int
    company_id: int
    sku: str
    name: str
    category: str
    unit: str
    current_stock: float
    reorder_level: float
    min_stock: float
    unit_cost: float
    stock_value: float = 0.0
    stock_status: str = "HEALTHY"
    supplier_name: Optional[str] = None
    vendor_id: Optional[int] = None
    warehouse_location: Optional[str] = None
    compatible_models: Optional[List[str]] = []
    notes: Optional[str] = None
    is_active: bool = True
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class SparePartMovementResponse(BaseModel):
    id: int
    spare_part_id: int
    spare_part_name: Optional[str] = None
    sku: Optional[str] = None
    movement_type: str
    quantity_delta: float
    previous_stock: float
    new_stock: float
    unit_cost: Optional[float] = None
    reference_type: Optional[str] = None
    reference_id: Optional[int] = None
    vehicle_id: Optional[int] = None
    notes: Optional[str] = None
    performed_by: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}


# ===========================================================================
# Preventive Schedules & Breakdown Tickets
# ===========================================================================

class MaintenanceScheduleCreate(BaseModel):
    vehicle_id: int
    title: str = Field(..., min_length=1, max_length=255)
    service_type: str = "PREVENTIVE_SERVICE"
    interval_km: Optional[float] = Field(None, gt=0)
    interval_days: Optional[int] = Field(None, gt=0)
    last_performed_odometer: Optional[float] = Field(None, ge=0)
    last_performed_date: Optional[datetime] = None
    estimated_cost: Optional[float] = Field(None, ge=0)
    reminder_km_before: float = Field(500.0, ge=0)
    reminder_days_before: int = Field(7, ge=0)


class MaintenanceScheduleUpdate(BaseModel):
    title: Optional[str] = None
    service_type: Optional[str] = None
    interval_km: Optional[float] = Field(None, gt=0)
    interval_days: Optional[int] = Field(None, gt=0)
    last_performed_odometer: Optional[float] = Field(None, ge=0)
    last_performed_date: Optional[datetime] = None
    estimated_cost: Optional[float] = Field(None, ge=0)
    reminder_km_before: Optional[float] = Field(None, ge=0)
    reminder_days_before: Optional[int] = Field(None, ge=0)
    is_active: Optional[bool] = None


class MaintenanceScheduleResponse(BaseModel):
    id: int
    company_id: int
    vehicle_id: int
    vehicle_plate: Optional[str] = None
    current_odometer: Optional[float] = None
    title: str
    service_type: str
    interval_km: Optional[float] = None
    interval_days: Optional[int] = None
    last_performed_odometer: Optional[float] = None
    last_performed_date: Optional[datetime] = None
    next_due_odometer: Optional[float] = None
    next_due_date: Optional[datetime] = None
    estimated_cost: Optional[float] = None
    reminder_km_before: float
    reminder_days_before: int
    due_status: str = "NOT_DUE"
    is_active: bool = True

    model_config = {"from_attributes": True}


class BreakdownTicketCreate(BaseModel):
    vehicle_id: Optional[int] = None
    driver_id: Optional[int] = None
    trip_id: Optional[int] = None
    title: str = Field(..., min_length=1, max_length=255)
    description: str = Field(..., min_length=1, max_length=2000)
    severity: str = "HIGH"
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    location_text: Optional[str] = None
    odometer: Optional[float] = Field(None, ge=0)
    photo_urls: Optional[List[str]] = None


class BreakdownTicketUpdate(BaseModel):
    status: Optional[str] = None
    severity: Optional[str] = None
    assigned_mechanic: Optional[str] = None
    assigned_vendor_id: Optional[int] = None
    resolution_notes: Optional[str] = None
    estimated_cost: Optional[float] = Field(None, ge=0)
    create_maintenance_record: Optional[bool] = False


class BreakdownTicketResponse(BaseModel):
    id: int
    business_id: str
    company_id: int
    vehicle_id: int
    vehicle_plate: Optional[str] = None
    driver_id: Optional[int] = None
    driver_name: Optional[str] = None
    trip_id: Optional[int] = None
    title: str
    description: str
    severity: str
    status: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    location_text: Optional[str] = None
    odometer: Optional[float] = None
    photo_urls: Optional[List[str]] = []
    assigned_mechanic: Optional[str] = None
    assigned_vendor_id: Optional[int] = None
    maintenance_record_id: Optional[int] = None
    resolution_notes: Optional[str] = None
    estimated_cost: Optional[float] = None
    reported_at: datetime
    acknowledged_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None

    model_config = {"from_attributes": True}
