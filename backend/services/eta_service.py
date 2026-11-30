from datetime import datetime, timedelta, timezone
from typing import Optional
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession
from models.trip_domain import Trip, TripStatus
from models.location_tracking import VehicleCurrentLocation, DriverLocation
from services.routing_service import RoutingService
import logging


logger = logging.getLogger(__name__)

class EtaService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.routing_service = RoutingService()

    async def _resolve_current_coordinates(self, trip: Trip) -> tuple[Optional[float], Optional[float]]:
        """Resolves the most recent verified coordinates for a vehicle or driver on a trip."""
        # 1. Check vehicle current location table
        if trip.vehicle_id:
            stmt_v = select(VehicleCurrentLocation).where(VehicleCurrentLocation.vehicle_id == trip.vehicle_id)
            res_v = await self.db.execute(stmt_v)
            v_loc = res_v.scalars().first()
            if v_loc and v_loc.latitude is not None and v_loc.longitude is not None:
                return v_loc.latitude, v_loc.longitude

        # 2. Check latest driver location ping
        if trip.driver_id:
            stmt_d = (
                select(DriverLocation)
                .where(DriverLocation.driver_id == trip.driver_id)
                .order_by(desc(DriverLocation.timestamp))
                .limit(1)
            )
            res_d = await self.db.execute(stmt_d)
            d_loc = res_d.scalars().first()
            if d_loc and d_loc.latitude is not None and d_loc.longitude is not None:
                return d_loc.latitude, d_loc.longitude

        # 3. Fallback to origin coordinates if trip just dispatched
        if trip.origin_lat is not None and trip.origin_lng is not None:
            return trip.origin_lat, trip.origin_lng

        return None, None

    async def calculate_eta_for_trip(self, trip: Trip) -> Optional[datetime]:
        """
        Calculates the real-time ETA for an IN_PROGRESS trip using Google Maps / RoutingEngine
        and the vehicle or driver's last known location.
        """
        if trip.status != TripStatus.IN_PROGRESS:
            return None
            
        if not trip.destination_lat or not trip.destination_lng:
            return None
            
        curr_lat, curr_lng = await self._resolve_current_coordinates(trip)
        if curr_lat is None or curr_lng is None:
            return None
            
        try:
            # Query the routing provider for the remaining route duration
            route_estimate = await self.routing_service.estimate_route(
                origin="Current Location",
                destination="Destination",
                origin_lat=curr_lat,
                origin_lng=curr_lng,
                destination_lat=trip.destination_lat,
                destination_lng=trip.destination_lng
            )
            
            if route_estimate and route_estimate.duration_hours:
                return datetime.now(timezone.utc) + timedelta(hours=route_estimate.duration_hours)
                
        except Exception as e:
            logger.error(f"Failed to calculate real-time ETA for trip {trip.id}: {e}")
            
        return None
        
    async def enrich_trip_response(self, trip: Trip) -> dict:
        """
        Returns a dict that can be used to update a TripResponse dict.
        """
        eta = await self.calculate_eta_for_trip(trip)
        return {"estimated_arrival_time": eta}
