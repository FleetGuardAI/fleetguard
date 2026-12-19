"""
FleetGuard — Vehicle Service
Domain service orchestrating business rules for Vehicle Management.
"""

from typing import Optional, Sequence
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from infrastructure.uow import AbstractUnitOfWork

from models.operational_event import OperationalEvent, EventType, EntityType
from models.vehicle_domain import Vehicle, VehicleStatus
from repositories.vehicle_repository import VehicleRepository


class VehicleService:
    """
    Coordinates Vehicle Domain business rules.
    Receives Canonical Events or handles read-only queries from the API.
    """

    def __init__(self, uow: AbstractUnitOfWork):
        self.uow = uow

    async def apply_verified_event(self, event: OperationalEvent) -> None:
        """
        Single entry point for state mutation in the Vehicle Domain.
        Reads a verified OperationalEvent and applies business rules.
        """
        if event.entity_type != EntityType.VEHICLE:
            return  # The vehicle domain only cares about Vehicle entities

        payload = event.payload or {}
        
        # Determine registration number from entity_id or payload
        registration_number = payload.get("registration_number", event.entity_id)

        # Route by event type
        if event.event_type in (EventType.VEHICLE_REGISTERED, EventType.VEHICLE_ASSIGNED):
            await self._record_vehicle_registered(
                registration_number=registration_number,
                payload=payload,
                origin_id=str(event.id),
                company_id=event.company_id
            )

        elif event.event_type == EventType.VEHICLE_STATUS_CHANGED:
            await self._record_vehicle_status_changed(
                registration_number=registration_number,
                payload=payload,
                origin_id=str(event.id),
                company_id=event.company_id
            )

    async def _record_vehicle_registered(
        self, registration_number: str, payload: dict, origin_id: str, company_id: Optional[int] = None
    ) -> None:
        if not company_id:
            return
        vehicle = await self.uow.repositories.vehicle.get_vehicle_by_registration(registration_number, company_id=company_id)
        session = getattr(self.uow, "session", None)
        if session is not None:
            from models.company import Company
            has_real_company = await session.get(Company, company_id) is not None
        else:
            has_real_company = False

        if vehicle:
            if vehicle.status != VehicleStatus.ACTIVE and has_real_company:
                from services.subscription_service import enforce_vehicle_limit
                await enforce_vehicle_limit(session, company_id=company_id, additional_active=1)
                vehicle.status = VehicleStatus.ACTIVE
        else:
            if has_real_company:
                from services.subscription_service import enforce_vehicle_limit
                await enforce_vehicle_limit(session, company_id=company_id, additional_active=1)
            vehicle = Vehicle(
                registration_number=registration_number,
                make=payload.get("make", "Unknown"),
                model=payload.get("model"),
                year=payload.get("year"),
                tank_capacity=payload.get("tank_capacity", 400.0),
                vin=payload.get("vin"),
                engine_number=payload.get("engine_number"),
                ownership_info=payload.get("ownership_info"),
                status=VehicleStatus.ACTIVE,
                origin_type="verified_event",
                origin_id=origin_id,
                company_id=company_id
            )
        await self.uow.repositories.vehicle.upsert_vehicle(vehicle)
        
    async def _record_vehicle_updated(
        self, registration_number: str, payload: dict, origin_id: str, company_id: Optional[int] = None
    ) -> None:
        if not company_id:
            return
        vehicle = await self.uow.repositories.vehicle.get_vehicle_by_registration(registration_number, company_id=company_id)
        if not vehicle or vehicle.company_id != company_id:
            return

        if "make" in payload:
            vehicle.make = payload["make"]
        if "model" in payload:
            vehicle.model = payload["model"]
        if "year" in payload:
            vehicle.year = payload["year"]
        if "tank_capacity" in payload:
            vehicle.tank_capacity = payload["tank_capacity"]
        if "vin" in payload:
            vehicle.vin = payload["vin"]
        if "engine_number" in payload:
            vehicle.engine_number = payload["engine_number"]
        if "ownership_info" in payload:
            vehicle.ownership_info = payload["ownership_info"]
            
        vehicle.origin_type = "verified_event"
        vehicle.origin_id = origin_id
        
        await self.uow.repositories.vehicle.upsert_vehicle(vehicle)

    async def _record_vehicle_status_changed(
        self, registration_number: str, payload: dict, origin_id: str, company_id: Optional[int] = None
    ) -> None:
        if not company_id:
            return
        vehicle = await self.uow.repositories.vehicle.get_vehicle_by_registration(registration_number, company_id=company_id)
        if not vehicle or vehicle.company_id != company_id:
            return
            
        new_status = payload.get("status")
        if new_status:
            try:
                parsed_status = VehicleStatus(new_status)
                session = getattr(self.uow, "session", None)
                if (
                    parsed_status == VehicleStatus.ACTIVE
                    and vehicle.status != VehicleStatus.ACTIVE
                    and session is not None
                ):
                    from models.company import Company
                    if await session.get(Company, company_id) is not None:
                        from services.subscription_service import enforce_vehicle_limit
                        await enforce_vehicle_limit(session, company_id=company_id, additional_active=1)
                vehicle.status = parsed_status
                vehicle.origin_type = "verified_event"
                vehicle.origin_id = origin_id
                await self.uow.repositories.vehicle.upsert_vehicle(vehicle)
            except ValueError:
                pass # Invalid status enum

    # --- Read APIs ---

    async def get_vehicle(self, vehicle_id: int, company_id: Optional[int] = None) -> Optional[Vehicle]:
        return await self.uow.repositories.vehicle.get_vehicle_by_id(vehicle_id, company_id=company_id)

    async def search_vehicles(
        self, 
        is_active: Optional[bool] = None, 
        limit: int = 50, 
        offset: int = 0,
        company_id: Optional[int] = None,
        search: Optional[str] = None,
        status: Optional[str] = None
    ) -> Sequence[Vehicle]:
        return await self.uow.repositories.vehicle.search_vehicles(
            is_active=is_active, 
            limit=limit, 
            offset=offset, 
            company_id=company_id,
            search=search,
            status=status
        )
