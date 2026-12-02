"""
FleetGuard — Maintenance Repository
Handles company-scoped database operations for Maintenance, Parts, Schedules, and Breakdowns.
"""

from typing import Optional, Sequence
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.maintenance_domain import (
    MaintenanceRecord,
    MaintenanceTask,
    MaintenanceStatus,
    SparePart,
    MaintenanceSchedule,
    BreakdownTicket,
)


class MaintenanceRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_maintenance_by_id(
        self,
        maintenance_id: int,
        company_id: Optional[int] = None,
        for_update: bool = False,
    ) -> Optional[MaintenanceRecord]:
        stmt = select(MaintenanceRecord).where(MaintenanceRecord.id == maintenance_id)
        if company_id is not None:
            stmt = stmt.where(MaintenanceRecord.company_id == company_id)
        if for_update:
            stmt = stmt.with_for_update()
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_maintenance_by_business_id(
        self,
        business_id: str,
        for_update: bool = False,
    ) -> Optional[MaintenanceRecord]:
        stmt = select(MaintenanceRecord).where(MaintenanceRecord.business_id == business_id)
        if for_update:
            stmt = stmt.with_for_update()
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_maintenance_by_vehicle(
        self,
        vehicle_id: int,
        company_id: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[MaintenanceRecord]:
        stmt = select(MaintenanceRecord).where(MaintenanceRecord.vehicle_id == vehicle_id)
        if company_id is not None:
            stmt = stmt.where(MaintenanceRecord.company_id == company_id)
        stmt = stmt.order_by(MaintenanceRecord.id.desc()).offset(offset).limit(limit)
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def search_maintenance(
        self,
        company_id: Optional[int] = None,
        status: Optional[MaintenanceStatus] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[MaintenanceRecord]:
        query = select(MaintenanceRecord)
        if company_id is not None:
            query = query.where(MaintenanceRecord.company_id == company_id)
        if status is not None:
            query = query.where(MaintenanceRecord.status == status)
        query = query.order_by(MaintenanceRecord.id.desc()).offset(offset).limit(limit)
        result = await self.db.execute(query)
        return result.scalars().all()

    async def upsert_maintenance_record(self, record: MaintenanceRecord) -> MaintenanceRecord:
        self.db.add(record)
        await self.db.flush()
        await self.db.refresh(record)
        return record

    async def get_task_by_id(self, task_id: int) -> Optional[MaintenanceTask]:
        return await self.db.get(MaintenanceTask, task_id)

    async def upsert_maintenance_task(self, task: MaintenanceTask) -> MaintenanceTask:
        self.db.add(task)
        await self.db.flush()
        await self.db.refresh(task)
        return task

    async def get_spare_part(self, part_id: int, company_id: int) -> Optional[SparePart]:
        stmt = select(SparePart).where(SparePart.id == part_id, SparePart.company_id == company_id)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_breakdown_ticket(self, ticket_id: int, company_id: int) -> Optional[BreakdownTicket]:
        stmt = select(BreakdownTicket).where(BreakdownTicket.id == ticket_id, BreakdownTicket.company_id == company_id)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_schedule(self, schedule_id: int, company_id: int) -> Optional[MaintenanceSchedule]:
        stmt = select(MaintenanceSchedule).where(MaintenanceSchedule.id == schedule_id, MaintenanceSchedule.company_id == company_id)
        return (await self.db.execute(stmt)).scalar_one_or_none()
