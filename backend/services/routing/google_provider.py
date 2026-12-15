"""
FleetGuard — Google Routes API Provider
Delegates to MapsService for tier-aware Essentials (`TRAFFIC_UNAWARE`) and
Pro (`TRAFFIC_AWARE`) route calculation with strict `X-Goog-FieldMask` guardrails.
"""

import logging
from typing import Any, Dict, List, Optional

from config import settings
from services.maps_service import (
    ESSENTIALS_MODE,
    PRO_MODE,
    GoogleMapsProvider,
    MapsService,
)
from services.routing.base import BaseRoutingProvider
from services.routing.schemas import RouteCalculationInput

logger = logging.getLogger("fleetguard.routing.google")


class GoogleRoutesProvider(BaseRoutingProvider):
    def __init__(
        self,
        api_key: Optional[str] = None,
        maps_service: Optional[MapsService] = None,
    ):
        self.api_key = api_key if api_key is not None else settings.GOOGLE_MAPS_API_KEY
        self._maps_service = maps_service or (
            MapsService(provider=GoogleMapsProvider(api_key=self.api_key))
            if api_key is not None
            else MapsService()
        )

    @property
    def name(self) -> str:
        return "google"

    @property
    def supports_truck_restrictions(self) -> bool:
        return False

    @property
    def supports_tolls(self) -> bool:
        # TollInfo is an Enterprise SKU field and intentionally omitted from X-Goog-FieldMask
        return False

    async def compute_routes(self, req: RouteCalculationInput) -> List[Dict[str, Any]]:
        if not self.api_key:
            raise ValueError("Google Maps API key is not configured in backend environment.")

        mode = getattr(req, "mode", ESSENTIALS_MODE) or ESSENTIALS_MODE
        route_res = await self._maps_service.compute_route(
            req.origin_lat,
            req.origin_lng,
            req.destination_lat,
            req.destination_lng,
            mode=mode,
            avoid_tolls=req.avoid_tolls,
            avoid_highways=req.avoid_highways,
        )

        if not route_res.encoded_polyline and route_res.distance_km == 0.0 and route_res.duration_seconds == 0:
            if route_res.stale:
                return [{
                    "distance_km": 0.0,
                    "duration_hours": 0.0,
                    "duration_seconds": 0,
                    "polyline": "",
                    "toll_estimate": None,
                    "tolls_available": False,
                    "summary": "Cached/Fallback Route Unavailable (Quota Exceeded)",
                    "traffic_aware": mode == PRO_MODE,
                    "stale": True,
                    "vehicle_restrictions_supported": False,
                    "suitability_warning": None,
                    "provider": self.name,
                }]
            return []

        return [{
            "distance_km": route_res.distance_km,
            "duration_hours": route_res.duration_hours,
            "duration_seconds": route_res.duration_seconds,
            "polyline": route_res.encoded_polyline,
            "toll_estimate": None,
            "tolls_available": False,
            "summary": "Google Route (Traffic-Aware)" if mode == PRO_MODE else "Google Route (Essentials)",
            "traffic_aware": mode == PRO_MODE,
            "stale": route_res.stale,
            "vehicle_restrictions_supported": False,
            "suitability_warning": (
                "Passenger vehicle road network used; physical commercial vehicle restrictions (height/axle) not fully validated by Google Routes."
                if req.vehicle_class and req.vehicle_class.upper() in ["HEAVY_DUTY", "TRAILER", "TANKER"]
                else None
            ),
            "provider": self.name,
        }]
