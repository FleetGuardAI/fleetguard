"""
FleetGuard — Fuel State Repository
Handles database operations for the Fuel State Domain (business state & ledger).
"""

from typing import Optional, Sequence
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from models.fuel_domain import FuelState, FuelTransaction


class FuelStateRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_transaction(self, transaction: FuelTransaction) -> FuelTransaction:
        self.db.add(transaction)
        await self.db.flush()
        await self.db.refresh(transaction)
        return transaction

    async def get_transaction_by_id(
        self, transaction_id: int, company_id: int
    ) -> Optional[FuelTransaction]:
        """
        Retrieve a fuel transaction scoped strictly to a company.
        company_id is mandatory to prevent cross-tenant IDOR.
        """
        if company_id is None:
            raise ValueError("company_id is mandatory for tenant-scoped fuel transaction lookup")
        stmt = (
            select(FuelTransaction)
            .where(FuelTransaction.id == transaction_id)
            .where(FuelTransaction.company_id == company_id)
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_transaction_by_id_unscoped(
        self, transaction_id: int
    ) -> Optional[FuelTransaction]:
        """
        Explicit privileged method for system-internal or super-admin operations only.
        """
        return await self.db.get(FuelTransaction, transaction_id)

    async def get_fuel_transactions_by_vehicle(self, vehicle_id: int, limit: int = 100) -> Sequence[FuelTransaction]:
        stmt = (
            select(FuelTransaction)
            .where(FuelTransaction.vehicle_id == vehicle_id)
            .order_by(FuelTransaction.timestamp.desc())
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return result.scalars().all()

    async def get_fuel_state_by_vehicle(self, vehicle_id: int) -> Optional[FuelState]:
        stmt = select(FuelState).where(FuelState.vehicle_id == vehicle_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def upsert_fuel_state(self, state: FuelState) -> FuelState:
        """
        Inserts or updates the fuel state for a vehicle.
        Since we might have race conditions, this is a basic upsert approach.
        """
        existing = await self.get_fuel_state_by_vehicle(state.vehicle_id)
        if existing:
            existing.current_level = state.current_level
            existing.source = state.source
            existing.reliability = state.reliability
            if state.last_operational_event_id is not None:
                existing.last_operational_event_id = state.last_operational_event_id
            await self.db.flush()
            return existing
        else:
            self.db.add(state)
            await self.db.flush()
            await self.db.refresh(state)
            return state
