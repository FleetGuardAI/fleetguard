"""
FleetGuard — Fuel Service
Domain service orchestrating business rules for Fuel Management.
"""

from datetime import datetime, timezone
from typing import Any, Optional, Sequence
import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infrastructure.uow import AbstractUnitOfWork
from models.document import Document
from models.driver_domain import Driver
from models.evidence import Evidence, EvidenceStatus, EvidenceType
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from models.fuel_domain import (
    FuelSource,
    FuelState,
    FuelStateReliability,
    FuelTransaction,
    FuelTransactionType,
)
from models.operational_event import (
    CaptureMethod,
    EntityType,
    EventType,
    OperationalEvent,
    VerificationStatus as OESVerificationStatus,
)
from models.trip_domain import Trip
from models.vehicle_domain import Vehicle
from repositories.operational_event_repository import OperationalEventRepository
from schemas.fuel_domain import FuelFill
from services.fuel_state_service import FuelStateService
from services.odometer_service import OdometerService


def _extract_session(db_or_uow: Any) -> AsyncSession:
    session = getattr(db_or_uow, "session", None) or getattr(db_or_uow, "_session", None)
    return session if session is not None else db_or_uow


class FuelService:
    """
    Coordinates Fuel Domain business rules.
    Acts as the entry point from the Processing Engine and Approval Queue to the Fuel Domain.
    Delegates state management to the FuelStateService.
    """

    def __init__(self, uow: Any):
        self.uow = uow
        self.fuel_state_service = FuelStateService(uow) if hasattr(uow, "repositories") else None

    async def create_transaction(
        self,
        *,
        company_id: int,
        created_by: int,
        vehicle_id: int,
        quantity_liters: float,
        price_per_liter: float,
        driver_id: Optional[int] = None,
        trip_id: Optional[int] = None,
        fuel_type: Optional[str] = "DIESEL",
        odometer: Optional[float] = None,
        station: Optional[str] = None,
        receipt_url: Optional[str] = None,
        occurred_at: Optional[datetime] = None,
        description: Optional[str] = None,
        receipt_document_id: Optional[str] = None,
        receipt_sha256: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        source_channel: Optional[str] = None,
    ) -> tuple[FuelTransaction, OperationalEvent]:
        """
        Atomically record an authoritative fuel fill inside the caller's DB transaction:
        1. Deduplicate by idempotency_key when provided.
        2. Emit VERIFIED FUEL_FILLED OperationalEvent (and receipt Evidence if staged).
        3. Create APPROVED Expense + linked FuelTransaction + FuelState + Vehicle odometer.
        """
        db = _extract_session(self.uow)
        idem_key = idempotency_key.strip() if idempotency_key and idempotency_key.strip() else None
        if idem_key:
            existing_exp = (
                await db.execute(
                    select(Expense).where(
                        Expense.company_id == company_id,
                        Expense.idempotency_key == idem_key,
                    )
                )
            ).scalar_one_or_none()
            if existing_exp is not None:
                existing_tx = (
                    await db.execute(
                        select(FuelTransaction).where(
                            FuelTransaction.company_id == company_id,
                            FuelTransaction.expense_id == existing_exp.id,
                        )
                    )
                ).scalar_one_or_none()
                if existing_tx is not None:
                    existing_ev = (
                        await db.get(OperationalEvent, existing_tx.operational_event_id)
                        if existing_tx.operational_event_id
                        else None
                    )
                    return existing_tx, existing_ev

        staged_doc: Optional[Document] = None
        if receipt_document_id:
            try:
                doc_uuid = uuid.UUID(str(receipt_document_id).strip())
            except (ValueError, TypeError):
                raise HTTPException(400, "Invalid receipt_document_id format")
            staged_doc = (
                await db.execute(
                    select(Document).where(
                        Document.id == doc_uuid,
                        Document.company_id == company_id,
                    )
                )
            ).scalar_one_or_none()
            if staged_doc is None:
                raise HTTPException(404, "Receipt document not found")

        vehicle = await db.get(Vehicle, vehicle_id)
        if not vehicle or vehicle.company_id != company_id:
            raise HTTPException(404, f"Vehicle {vehicle_id} not found")

        resolved_driver_id = driver_id
        if resolved_driver_id is not None:
            driver = await db.get(Driver, resolved_driver_id)
            if not driver or driver.company_id != company_id:
                raise HTTPException(403, "Invalid driver")

        if trip_id is not None:
            trip = await db.get(Trip, trip_id)
            if not trip or trip.company_id != company_id:
                raise HTTPException(403, "Invalid trip")
            if resolved_driver_id is None:
                resolved_driver_id = trip.driver_id

        total_cost = round(float(quantity_liters) * float(price_per_liter), 2)
        event_time = occurred_at or datetime.now(timezone.utc)
        business_id = f"EXP-{str(uuid.uuid4())[:8].upper()}"
        receipt_ref = receipt_url or (staged_doc.storage_path if staged_doc else None)

        event_payload = {
            "vehicle_id": vehicle.id,
            "driver_id": resolved_driver_id,
            "trip_id": trip_id,
            "liters": float(quantity_liters),
            "price_per_liter": float(price_per_liter),
            "total_cost": total_cost,
            "fuel_type": fuel_type or "DIESEL",
            "station": station,
            "odometer_km": odometer,
            "expense_business_id": business_id,
        }
        if staged_doc is not None:
            event_payload["receipt_document_id"] = str(staged_doc.id)
        if receipt_sha256:
            event_payload["receipt_sha256"] = receipt_sha256

        capture = (
            CaptureMethod.API_INTEGRATION
            if source_channel and "DRIVER" in source_channel.upper()
            else CaptureMethod.MANUAL_ENTRY
        )

        op_event = await OperationalEventRepository(db).record_in_transaction(
            company_id=company_id,
            event_type=EventType.FUEL_FILLED,
            entity_type=EntityType.VEHICLE,
            entity_id=str(vehicle.id),
            occurred_at=event_time,
            capture_method=capture,
            verification_status=OESVerificationStatus.VERIFIED,
            created_by=f"user_{created_by}",
            payload=event_payload,
            notes=description,
        )

        if staged_doc is not None:
            staged_doc.target_type = "fuel_expense"
            staged_doc.target_id = business_id
            db.add(
                Evidence(
                    event_id=op_event.id,
                    evidence_type=EvidenceType.RECEIPT_DOCUMENT,
                    source=source_channel or "COPILOT_APPROVAL_QUEUE",
                    status=EvidenceStatus.COMPLETED,
                    summary=f"Fuel receipt ({staged_doc.original_filename})",
                    raw_data={
                        "document_id": str(staged_doc.id),
                        "path": staged_doc.storage_path,
                        "receipt_sha256": receipt_sha256,
                    },
                )
            )

        expense_meta = None
        if staged_doc is not None or receipt_sha256:
            expense_meta = {
                "receipt_document_id": str(staged_doc.id) if staged_doc else receipt_document_id,
                "receipt_sha256": receipt_sha256,
            }

        expense = Expense(
            business_id=business_id,
            company_id=company_id,
            category=ExpenseCategory.FUEL,
            amount=total_cost,
            currency="INR",
            status=ExpenseStatus.APPROVED,
            expense_date=event_time,
            description=description or f"Refuel at {station or 'Fuel Station'}",
            receipt_reference=receipt_ref,
            vehicle_id=vehicle_id,
            driver_id=resolved_driver_id,
            trip_id=trip_id,
            fuel_liters=float(quantity_liters),
            fuel_type=fuel_type or "DIESEL",
            price_per_liter=float(price_per_liter),
            fuel_station=station,
            odometer=odometer,
            expense_metadata=expense_meta,
            origin_type="driver_app_approved" if source_channel and "DRIVER" in source_channel.upper() else "manual_fuel_entry",
            origin_id=str(created_by),
            operational_event_id=op_event.id,
            idempotency_key=idem_key,
        )
        db.add(expense)
        await db.flush()

        if odometer is not None:
            OdometerService.update_odometer_if_valid(vehicle, odometer, event_time)
            db.add(vehicle)

        fuel_tx = FuelTransaction(
            company_id=company_id,
            vehicle_id=vehicle_id,
            driver_id=resolved_driver_id,
            trip_id=trip_id,
            expense_id=expense.id,
            transaction_type=FuelTransactionType.FILL,
            amount_liters=float(quantity_liters),
            fuel_type=fuel_type or "DIESEL",
            price_per_liter=float(price_per_liter),
            total_cost=total_cost,
            odometer=odometer,
            station=station,
            receipt_url=receipt_ref,
            origin_type="MANUAL_ENTRY",
            origin_id=str(created_by),
            operational_event_id=op_event.id,
            timestamp=event_time,
            description=description,
        )
        db.add(fuel_tx)

        fs_stmt = select(FuelState).where(FuelState.vehicle_id == vehicle_id)
        if db.bind is not None and db.bind.dialect.name != "sqlite":
            fs_stmt = fs_stmt.with_for_update()
        fuel_state = (await db.execute(fs_stmt)).scalar_one_or_none()
        tank_cap = vehicle.tank_capacity or 400.0

        if fuel_state:
            fuel_state.current_level = min(tank_cap, (fuel_state.current_level or 0.0) + float(quantity_liters))
            fuel_state.last_operational_event_id = str(op_event.id)
            fuel_state.last_updated_at = datetime.now(timezone.utc)
            db.add(fuel_state)
        else:
            fuel_state = FuelState(
                vehicle_id=vehicle_id,
                current_level=min(tank_cap, float(quantity_liters)),
                source=FuelSource.MANUAL,
                reliability=FuelStateReliability.MEDIUM,
                last_operational_event_id=str(op_event.id),
                last_updated_at=datetime.now(timezone.utc),
            )
            db.add(fuel_state)

        await db.flush()
        return fuel_tx, op_event

    async def apply_verified_event(self, event: OperationalEvent) -> None:
        """
        Single entry point for the Fuel Domain from the Processing Engine.
        Reads a verified OperationalEvent, maps it to internal domain concepts,
        and delegates to specialized internal services.
        """
        if event.entity_type != EntityType.VEHICLE:
            return  # The fuel domain only cares about Vehicle entities

        vehicle_id = int(event.entity_id)

        # Ensure vehicle exists
        vehicle = await self.uow.repositories.vehicle.get_vehicle_by_id(vehicle_id)
        if not vehicle:
            raise HTTPException(404, f"Vehicle {vehicle_id} not found")

        # Route by event type
        if event.event_type == EventType.FUEL_FILLED:
            payload = event.payload or {}
            
            fill_cmd = FuelFill(
                vehicle_id=vehicle_id,
                amount_liters=float(payload.get("liters", 0.0)),
                timestamp=event.occurred_at,
                description=event.notes or "Fuel fill from verified event"
            )
            await self.fuel_state_service.apply_verified_fuel_fill(fill_cmd, origin_event_id=str(event.id))
            
        elif event.event_type == EventType.FUEL_ALERT_TRIGGERED:
            # Future expansion
            pass
