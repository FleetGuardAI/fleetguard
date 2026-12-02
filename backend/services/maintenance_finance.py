"""
FleetGuard — Maintenance Financial Integration Service
Idempotently synchronizes completed maintenance records with an authoritative Expense claim.
"""

from datetime import datetime, timezone
import uuid
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.maintenance_domain import MaintenanceRecord, MaintenanceStatus
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus, PaymentStatus


async def ensure_maintenance_expense(db: AsyncSession, maintenance: MaintenanceRecord) -> Expense | None:
    """
    Centralizes expense creation & synchronization for Maintenance.
    Triggered ONLY when maintenance is COMPLETED and total cost > 0.
    Guarantees a 1:1 authoritative link (never duplicates expense records).
    """
    if maintenance.status != MaintenanceStatus.COMPLETED:
        return None

    cost = float(maintenance.cost or 0.0)
    if cost <= 0:
        return None

    # Reuse existing linked expense if present
    expense: Expense | None = None
    if maintenance.expense_id:
        expense = await db.get(Expense, maintenance.expense_id)

    if not expense:
        # Check idempotent match by origin_id/maintenance_id in case expense was created prior
        existing_res = await db.execute(
            select(Expense).where(
                Expense.company_id == maintenance.company_id,
                Expense.maintenance_id == maintenance.id,
            )
        )
        expense = existing_res.scalar_one_or_none()
        if expense:
            maintenance.expense_id = expense.id

    desc_text = maintenance.description or f"Vehicle Maintenance #{maintenance.business_id}"
    title_text = f"Maintenance: {maintenance.service_type or maintenance.category.value} ({maintenance.business_id})"

    if expense:
        # Synchronize cost ONLY while unapproved (preserve financial integrity after approval/payment)
        if expense.status in (ExpenseStatus.PENDING, ExpenseStatus.SUBMITTED, ExpenseStatus.UNDER_REVIEW, ExpenseStatus.PENDING_REVIEW):
            expense.amount = round(cost, 2)
            expense.description = desc_text
            expense.title = title_text
            expense.vehicle_id = maintenance.vehicle_id
            expense.driver_id = maintenance.driver_id
            expense.trip_id = maintenance.trip_id
            expense.expense_metadata = {
                "maintenance_business_id": maintenance.business_id,
                "service_type": maintenance.service_type,
                "workshop": maintenance.workshop or maintenance.service_provider,
                "invoice_number": maintenance.invoice_number,
                "parts_cost": float(maintenance.parts_cost or 0.0),
                "labour_cost": float(maintenance.labour_cost or 0.0),
                "other_cost": float(maintenance.other_cost or 0.0),
            }
            db.add(expense)
            await db.flush()
        return expense

    # Create authoritative Pending Expense with mandatory business_id & origin_id
    expense = Expense(
        business_id=f"EXP-MNT-{uuid.uuid4().hex[:8].upper()}",
        company_id=maintenance.company_id,
        vehicle_id=maintenance.vehicle_id,
        driver_id=maintenance.driver_id,
        trip_id=maintenance.trip_id,
        maintenance_id=maintenance.id,
        title=title_text,
        amount=round(cost, 2),
        category=ExpenseCategory.MAINTENANCE,
        status=ExpenseStatus.PENDING,
        payment_status=PaymentStatus.UNPAID,
        expense_date=maintenance.completed_date or datetime.now(timezone.utc),
        description=desc_text,
        submitted_by=maintenance.updated_by or maintenance.created_by or "system_maintenance",
        origin_type="maintenance",
        origin_id=maintenance.business_id,
        expense_metadata={
            "maintenance_business_id": maintenance.business_id,
            "service_type": maintenance.service_type,
            "workshop": maintenance.workshop or maintenance.service_provider,
            "invoice_number": maintenance.invoice_number,
            "parts_cost": float(maintenance.parts_cost or 0.0),
            "labour_cost": float(maintenance.labour_cost or 0.0),
            "other_cost": float(maintenance.other_cost or 0.0),
        },
    )
    db.add(expense)
    await db.flush()
    maintenance.expense_id = expense.id
    return expense
