"""
FleetGuard — Expense Repository
Data access layer for the Authoritative Expense Domain with entity joins,
multi-criteria search, pagination, and financial analytics aggregations.
"""

from typing import Optional, Sequence, Tuple, List, Dict, Any
from datetime import datetime
from sqlalchemy import select, func, and_, or_, desc, extract, case
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from models.expense_domain import (
    Expense, ExpenseCategory, ExpenseStatus, PaymentStatus, VerificationStatus
)
from models.vehicle_domain import Vehicle
from models.driver_domain import Driver


class ExpenseRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def upsert_expense(self, expense: Expense) -> Expense:
        self.db.add(expense)
        await self.db.flush()
        await self.db.refresh(expense)
        return expense

    async def get_expense_with_details(self, expense_id: int, company_id: Optional[int] = None) -> Optional[Tuple[Expense, Optional[str], Optional[str]]]:
        """Fetch expense by ID with joined vehicle registration and driver name."""
        stmt = (
            select(
                Expense,
                Vehicle.registration_number.label("vehicle_plate"),
                Driver.name.label("driver_name")
            )
            .outerjoin(Vehicle, Expense.vehicle_id == Vehicle.id)
            .outerjoin(Driver, Expense.driver_id == Driver.id)
            .where(Expense.id == expense_id)
        )
        if company_id is not None:
            stmt = stmt.where(Expense.company_id == company_id)
        result = await self.db.execute(stmt)
        return result.first()

    async def get_expense_by_id(self, expense_id: int, company_id: Optional[int] = None) -> Optional[Expense]:
        stmt = select(Expense).where(Expense.id == expense_id)
        if company_id is not None:
            stmt = stmt.where(Expense.company_id == company_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_expense_by_business_id(self, business_id: str) -> Optional[Expense]:
        stmt = select(Expense).where(Expense.business_id == business_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_expenses_by_trip(
        self, trip_id: int, company_id: Optional[int] = None, limit: int = 200
    ) -> Sequence[Expense]:
        """Fetch all expense claims associated with a specific trip."""
        stmt = select(Expense).where(Expense.trip_id == trip_id)
        if company_id is not None:
            stmt = stmt.where(Expense.company_id == company_id)
        stmt = stmt.order_by(desc(Expense.expense_date)).limit(limit)
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def search_expenses_with_details(
        self,
        category: Optional[str] = None,
        status: Optional[str] = None,
        payment_status: Optional[str] = None,
        verification_status: Optional[str] = None,
        vehicle_id: Optional[int] = None,
        driver_id: Optional[int] = None,
        trip_id: Optional[int] = None,
        search: Optional[str] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        min_amount: Optional[float] = None,
        max_amount: Optional[float] = None,
        has_receipt: Optional[bool] = None,
        limit: int = 50,
        offset: int = 0,
        company_id: Optional[int] = None
    ) -> Tuple[List[Tuple[Expense, Optional[str], Optional[str]]], int]:
        """
        Search expenses with full joins, flexible criteria, total count, and pagination.
        """
        base_stmt = (
            select(
                Expense,
                Vehicle.registration_number.label("vehicle_plate"),
                Driver.name.label("driver_name")
            )
            .outerjoin(Vehicle, Expense.vehicle_id == Vehicle.id)
            .outerjoin(Driver, Expense.driver_id == Driver.id)
        )
        count_stmt = select(func.count(Expense.id)).outerjoin(Vehicle, Expense.vehicle_id == Vehicle.id).outerjoin(Driver, Expense.driver_id == Driver.id)

        filters = []
        if company_id is not None:
            filters.append(Expense.company_id == company_id)

        if category and category.lower() != "all":
            canonical_cat = ExpenseCategory.normalize(category)
            filters.append(Expense.category == canonical_cat)

        if status and status.lower() != "all":
            stat_upper = status.upper()
            filters.append(Expense.status == stat_upper)

        if payment_status and payment_status.lower() != "all":
            filters.append(Expense.payment_status == payment_status.upper())

        if verification_status and verification_status.lower() != "all":
            filters.append(Expense.verification_status == verification_status.upper())

        if vehicle_id:
            filters.append(Expense.vehicle_id == vehicle_id)

        if driver_id:
            filters.append(Expense.driver_id == driver_id)

        if trip_id:
            filters.append(Expense.trip_id == trip_id)

        if start_date:
            filters.append(Expense.expense_date >= start_date)

        if end_date:
            filters.append(Expense.expense_date <= end_date)

        if min_amount is not None:
            filters.append(Expense.amount >= min_amount)

        if max_amount is not None:
            filters.append(Expense.amount <= max_amount)

        if has_receipt is True:
            filters.append(and_(Expense.receipt_reference.isnot(None), Expense.receipt_reference != ""))
        elif has_receipt is False:
            filters.append(or_(Expense.receipt_reference.is_(None), Expense.receipt_reference == ""))

        if search:
            q = f"%{search.strip()}%"
            filters.append(
                or_(
                    Expense.business_id.ilike(q),
                    Expense.title.ilike(q),
                    Expense.description.ilike(q),
                    Vehicle.registration_number.ilike(q),
                    Driver.name.ilike(q),
                    Expense.fuel_station.ilike(q)
                )
            )

        if filters:
            base_stmt = base_stmt.where(and_(*filters))
            count_stmt = count_stmt.where(and_(*filters))

        base_stmt = base_stmt.order_by(Expense.expense_date.desc(), Expense.id.desc()).limit(limit).offset(offset)

        count_res = await self.db.execute(count_stmt)
        total_count = count_res.scalar_one() or 0

        res = await self.db.execute(base_stmt)
        rows = res.all()

        return rows, total_count

    async def calculate_analytics(
        self,
        company_id: Optional[int] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        status: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Aggregate operational financial analytics cleanly separating claimed, pending, approved, rejected, and paid.
        """
        filters = []
        if company_id is not None:
            filters.append(Expense.company_id == company_id)
        if start_date:
            filters.append(Expense.expense_date >= start_date)
        if end_date:
            filters.append(Expense.expense_date <= end_date)
        if status and status.lower() != "all":
            filters.append(Expense.status == status.upper())

        where_clause = and_(*filters) if filters else True

        # Summary KPIs
        kpi_stmt = select(
            func.coalesce(func.sum(Expense.amount), 0.0).label("total_claimed"),
            func.coalesce(func.sum(case((Expense.status.in_([ExpenseStatus.PENDING, ExpenseStatus.PENDING_REVIEW, ExpenseStatus.SUBMITTED, ExpenseStatus.UNDER_REVIEW]), Expense.amount), else_=0.0)), 0.0).label("total_pending"),
            func.coalesce(func.sum(case((Expense.status == ExpenseStatus.APPROVED, func.coalesce(Expense.approved_amount, Expense.amount)), else_=0.0)), 0.0).label("total_approved"),
            func.coalesce(func.sum(case((Expense.status == ExpenseStatus.REJECTED, Expense.amount), else_=0.0)), 0.0).label("total_rejected"),
            func.coalesce(func.sum(case((Expense.payment_status == PaymentStatus.PAID, func.coalesce(Expense.approved_amount, Expense.amount)), else_=0.0)), 0.0).label("total_paid"),
            func.coalesce(func.sum(case((and_(Expense.status == ExpenseStatus.APPROVED, Expense.payment_status != PaymentStatus.PAID), func.coalesce(Expense.approved_amount, Expense.amount)), else_=0.0)), 0.0).label("total_outstanding"),
            func.count(Expense.id).label("total_claims_count"),
            func.count(case((Expense.status.in_([ExpenseStatus.PENDING, ExpenseStatus.PENDING_REVIEW, ExpenseStatus.SUBMITTED, ExpenseStatus.UNDER_REVIEW]), 1))).label("pending_count"),
            func.count(case((Expense.status == ExpenseStatus.APPROVED, 1))).label("approved_count"),
            func.count(case((Expense.status == ExpenseStatus.REJECTED, 1))).label("rejected_count")
        ).where(where_clause)

        kpi_res = await self.db.execute(kpi_stmt)
        kpi_row = kpi_res.one()

        # Category Breakdown - based on approved amounts for accounting validity, but fallback to claimed if all
        cat_stmt = select(
            Expense.category,
            func.coalesce(func.sum(case((Expense.status == ExpenseStatus.APPROVED, func.coalesce(Expense.approved_amount, Expense.amount)), else_=0.0)), 0.0).label("approved_sum"),
            func.coalesce(func.sum(Expense.amount), 0.0).label("claimed_sum"),
            func.count(Expense.id).label("claim_count")
        ).where(where_clause).group_by(Expense.category)

        cat_res = await self.db.execute(cat_stmt)
        cat_rows = cat_res.all()

        total_app = float(kpi_row.total_approved) or 1.0  # avoid division by zero
        breakdowns = []
        for r in cat_rows:
            cat_name = r[0].value if hasattr(r[0], "value") else str(r[0])
            amt = float(r[1]) if kpi_row.total_approved > 0 else float(r[2])
            divisor = float(kpi_row.total_approved) if kpi_row.total_approved > 0 else (float(kpi_row.total_claimed) or 1.0)
            pct = round((amt / divisor) * 100, 1)
            count = int(r[3])
            avg = round(amt / count, 2) if count > 0 else 0.0
            
            label_map = {
                "FUEL": "Fuel Fills",
                "MAINTENANCE": "Maintenance & Repairs",
                "REPAIR": "Repairs & Workshop",
                "TYRE": "Tyres",
                "TOLL": "Toll & FASTag",
                "PARKING": "Parking",
                "FINE": "Fines & Penalties",
                "PENALTY": "Fines & Penalties",
                "FOOD_ALLOWANCE": "Food & Daily Allowance",
                "ALLOWANCE": "Food & Daily Allowance",
                "SALARY": "Driver Salary",
                "LOADING": "Loading / Unloading",
                "UNLOADING": "Loading / Unloading",
                "DRIVER_ADVANCE": "Driver Advance",
                "DETENTION": "Detention Charges",
                "MISCELLANEOUS": "Miscellaneous",
                "OTHER": "Other Operational Costs"
            }
            breakdowns.append({
                "category": cat_name,
                "label": label_map.get(cat_name, cat_name.replace("_", " ").title()),
                "total_amount": amt,
                "percentage": pct,
                "claim_count": count,
                "avg_amount": avg
            })

        # Monthly Trend (last 6 months)
        monthly_trend = []
        try:
            month_stmt = select(
                func.to_char(Expense.expense_date, 'YYYY-MM').label("month"),
                func.coalesce(func.sum(Expense.amount), 0.0).label("claimed_amount"),
                func.coalesce(func.sum(case((Expense.status == ExpenseStatus.APPROVED, func.coalesce(Expense.approved_amount, Expense.amount)), else_=0.0)), 0.0).label("approved_amount"),
                func.count(Expense.id).label("claim_count")
            ).where(where_clause).group_by("month").order_by("month").limit(12)

            month_res = await self.db.execute(month_stmt)
            month_rows = month_res.all()
            monthly_trend = [
                {
                    "month": str(r[0]),
                    "claimed_amount": float(r[1]),
                    "approved_amount": float(r[2]),
                    "claim_count": int(r[3])
                }
                for r in month_rows
            ]
        except Exception:
            monthly_trend = []

        return {
            "total_claimed": float(kpi_row.total_claimed),
            "total_pending": float(kpi_row.total_pending),
            "total_approved": float(kpi_row.total_approved),
            "total_rejected": float(kpi_row.total_rejected),
            "total_paid": float(kpi_row.total_paid),
            "total_outstanding_payments": float(kpi_row.total_outstanding),
            "total_claims_count": int(kpi_row.total_claims_count),
            "pending_count": int(kpi_row.pending_count),
            "approved_count": int(kpi_row.approved_count),
            "rejected_count": int(kpi_row.rejected_count),
            "category_breakdown": breakdowns,
            "monthly_trend": monthly_trend
        }
