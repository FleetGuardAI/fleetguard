"""
FleetGuard — Location & Routing API Router
Provides APIs for location autocomplete, place details, and route calculation.
"""

from fastapi import APIRouter, Depends, Query, HTTPException
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from database import get_db
from services.auth_service import get_current_user
from models.user import User
from services.location_provider import LocationProvider, LocationProviderError
from services.maps_service import maps_service
from services.routing_provider import RoutingProvider
from schemas.location import (
    PlacePrediction,
    PlaceDetails,
    ReverseGeocodeResponse,
    RouteCalculationRequest,
    RouteCalculationResponse,
)

router = APIRouter(prefix="/v1", tags=["Location & Routing"])

@router.get("/locations/autocomplete", response_model=List[PlacePrediction])
async def autocomplete_location(
    query: str = Query(..., min_length=2),
    session_token: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user)
) -> List[PlacePrediction]:
    """Get location autocomplete predictions based on a query string."""
    provider = LocationProvider()
    try:
        return await provider.autocomplete(query, session_token)
    except LocationProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)

@router.get("/locations/details", response_model=PlaceDetails)
async def get_place_details(
    place_id: str = Query(...),
    session_token: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user)
) -> PlaceDetails:
    """Get precise coordinates and formatted address for a place ID."""
    provider = LocationProvider()
    try:
        details = await provider.get_place_details(place_id, session_token)
    except LocationProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    if not details:
        raise HTTPException(status_code=404, detail="Place not found or details unavailable")
    return details

@router.get("/locations/reverse-geocode", response_model=ReverseGeocodeResponse)
async def manual_reverse_geocode(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lng: float = Query(..., ge=-180.0, le=180.0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReverseGeocodeResponse:
    """Explicit manual dispatcher reverse-geocode lookup backed by the 3-decimal grid cache."""
    res = await maps_service.reverse_geocode(
        lat,
        lng,
        event_type="manual_lookup",
        db=db,
    )
    return ReverseGeocodeResponse(**res.to_dict())


@router.post("/routes/calculate", response_model=RouteCalculationResponse)
async def calculate_route(
    request: RouteCalculationRequest,
    current_user: User = Depends(get_current_user)
) -> RouteCalculationResponse:
    """Calculate driving route distance, duration, polyline, and tolls."""
    provider = RoutingProvider()
    try:
        return await provider.calculate_route(request)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except LocationProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    except RuntimeError as exc:
        msg = str(exc)
        lower = msg.lower()
        status_code = 503 if any(tok in lower for tok in ("quota", "unavailable", "timeout", "not configured")) else 502
        raise HTTPException(status_code=status_code, detail=msg)
