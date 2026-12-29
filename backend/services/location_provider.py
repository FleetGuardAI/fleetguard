"""
FleetGuard — Location Provider Service
Abstracts interaction with Places APIs (e.g. Google Places API).
"""

from contextlib import asynccontextmanager
import math
import httpx
from typing import List, Optional, Any
from config import settings
from schemas.location import PlacePrediction, PlaceDetails
import logging

logger = logging.getLogger(__name__)


class LocationProviderError(RuntimeError):
    """Raised when the upstream location provider fails or is misconfigured."""

    def __init__(self, detail: str, status_code: int = 502):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def _is_valid_coord(lat: Any, lng: Any) -> Optional[tuple[float, float]]:
    if lat is None or lng is None:
        return None
    try:
        la = float(lat)
        lo = float(lng)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(la) and math.isfinite(lo)):
        return None
    if not (-90.0 <= la <= 90.0 and -180.0 <= lo <= 180.0):
        return None
    if abs(la) < 1e-6 and abs(lo) < 1e-6:
        return None
    return la, lo


def sanitize_log_message(msg: Any, *secrets: Optional[str]) -> str:
    """FG-SEC-020: Redact secret API keys from exception and log messages."""
    text = str(msg)
    for secret in secrets:
        if secret and secret in text:
            text = text.replace(secret, "[REDACTED_API_KEY]")
    return text


class LocationProvider:
    def __init__(self):
        self.provider = settings.LOCATION_PROVIDER
        self.api_key = settings.GOOGLE_MAPS_API_KEY if self.provider == "google" else settings.GEOAPIFY_API_KEY
        self.timeout = 10.0
        self.client: Optional[httpx.AsyncClient] = None

    @asynccontextmanager
    async def _client_ctx(self):
        if self.client is not None:
            yield self.client
            return
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            yield client

    async def autocomplete(self, query: str, session_token: Optional[str] = None) -> List[PlacePrediction]:
        if not query or len(query) < 2:
            return []

        if self.provider not in ["google", "geoapify"] or not self.api_key:
            if getattr(settings, "OTP_MOCK_MODE", False) or getattr(settings, "TESTING", False):
                return [
                    PlacePrediction(
                        place_id=f"mock-{query}",
                        description=f"{query} (Simulated Dev Location)",
                        main_text=query,
                        secondary_text="Simulated Development Mode"
                    )
                ]
            logger.error(
                "Location autocomplete unavailable: provider=%s, api_key_configured=%s",
                self.provider,
                bool(self.api_key),
            )
            raise LocationProviderError(
                "Location autocomplete is not configured on the server (set LOCATION_PROVIDER=google and GOOGLE_MAPS_API_KEY).",
                status_code=503,
            )

        try:
            if self.provider == "geoapify":
                url = f"https://api.geoapify.com/v1/geocode/autocomplete"
                params = {
                    "text": query,
                    "apiKey": self.api_key,
                    "filter": "countrycode:in"
                }
                async with self._client_ctx() as client:
                    response = await client.get(url, params=params)
                response.raise_for_status()
                data = response.json()
                
                predictions = []
                for feature in data.get("features", []):
                    props = feature.get("properties", {})
                    place_id = props.get("place_id")
                    formatted = props.get("formatted", "")
                    city = props.get("city", "")
                    if not place_id:
                        continue
                    predictions.append(PlacePrediction(
                        place_id=place_id,
                        description=formatted,
                        main_text=formatted.split(",")[0],
                        secondary_text=city
                    ))
                return predictions

            # Google Places API (New) Autocomplete
            url = "https://places.googleapis.com/v1/places:autocomplete"
            headers = {
                "X-Goog-Api-Key": self.api_key,
                "Content-Type": "application/json"
            }
            payload = {
                "input": query,
                "includedRegionCodes": ["IN"]
            }
            if session_token:
                payload["sessionToken"] = session_token

            async with self._client_ctx() as client:
                response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()
            
            predictions = []
            for item in data.get("suggestions", []):
                pred = item.get("placePrediction")
                if not pred:
                    continue
                struct = pred.get("structuredFormat", {})
                description = pred.get("text", {}).get("text", "")
                main_text = struct.get("mainText", {}).get("text") or (
                    description.split(",")[0].strip() if description else ""
                )
                secondary_text = struct.get("secondaryText", {}).get("text", "")
                predictions.append(PlacePrediction(
                    place_id=pred.get("placeId", ""),
                    description=description or main_text,
                    main_text=main_text,
                    secondary_text=secondary_text
                ))
            return predictions
        except LocationProviderError:
            raise
        except httpx.HTTPStatusError as e:
            sanitized = sanitize_log_message(e.response.text, self.api_key)
            logger.error(f"Error fetching autocomplete HTTP {e.response.status_code}: {sanitized}")
            status_code = 429 if e.response.status_code == 429 else 502
            raise LocationProviderError(
                f"Upstream Places autocomplete failed (HTTP {e.response.status_code}). Check Places API (New) and server API key restrictions.",
                status_code=status_code,
            )
        except Exception as e:
            sanitized = sanitize_log_message(e, self.api_key)
            logger.error(f"Error fetching autocomplete: {sanitized}")
            raise LocationProviderError(
                f"Upstream Places autocomplete failed: {sanitized}",
                status_code=502,
            )

    async def get_place_details(self, place_id: str, session_token: Optional[str] = None) -> Optional[PlaceDetails]:
        if not place_id:
            return None

        if self.provider not in ["google", "geoapify"] or not self.api_key:
            if getattr(settings, "OTP_MOCK_MODE", False) or getattr(settings, "TESTING", False):
                return PlaceDetails(
                    place_id=place_id,
                    formatted_address=f"Simulated Location {place_id}",
                    lat=28.6139,
                    lng=77.2090
                )
            logger.error(
                "Place details unavailable: provider=%s, api_key_configured=%s",
                self.provider,
                bool(self.api_key),
            )
            raise LocationProviderError(
                "Place details lookup is not configured on the server (set LOCATION_PROVIDER=google and GOOGLE_MAPS_API_KEY).",
                status_code=503,
            )

        try:
            if self.provider == "geoapify":
                url = "https://api.geoapify.com/v2/place-details"
                params = {
                    "id": place_id,
                    "apiKey": self.api_key
                }
                async with self._client_ctx() as client:
                    response = await client.get(url, params=params)
                response.raise_for_status()
                data = response.json()
                
                features = data.get("features", [])
                if not features:
                    return None
                    
                props = features[0].get("properties", {})
                coords = _is_valid_coord(props.get("lat"), props.get("lon"))
                if not coords:
                    return None
                return PlaceDetails(
                    place_id=place_id,
                    formatted_address=props.get("formatted", ""),
                    lat=coords[0],
                    lng=coords[1],
                )

            # Google Places API (New) Details
            url = f"https://places.googleapis.com/v1/places/{place_id}"
            headers = {
                "X-Goog-Api-Key": self.api_key,
                "X-Goog-FieldMask": "id,formattedAddress,location"
            }
            params = {}
            if session_token:
                params["sessionToken"] = session_token

            async with self._client_ctx() as client:
                response = await client.get(url, headers=headers, params=params)
            response.raise_for_status()
            data = response.json()

            location = data.get("location") or {}
            coords = _is_valid_coord(location.get("latitude"), location.get("longitude"))
            if not coords:
                return None
            return PlaceDetails(
                place_id=data.get("id", place_id),
                formatted_address=data.get("formattedAddress", ""),
                lat=coords[0],
                lng=coords[1],
            )
        except LocationProviderError:
            raise
        except httpx.HTTPStatusError as e:
            sanitized = sanitize_log_message(e.response.text, self.api_key)
            logger.error(f"Error fetching place details HTTP {e.response.status_code}: {sanitized}")
            status_code = 429 if e.response.status_code == 429 else 502
            raise LocationProviderError(
                f"Upstream Place details failed (HTTP {e.response.status_code}). Check Places API (New) and server API key restrictions.",
                status_code=status_code,
            )
        except Exception as e:
            sanitized = sanitize_log_message(e, self.api_key)
            logger.error(f"Error fetching place details: {sanitized}")
            raise LocationProviderError(
                f"Upstream Place details failed: {sanitized}",
                status_code=502,
            )

    async def reverse_geocode(
        self,
        lat: float,
        lng: float,
        *,
        event_type: str = "manual_lookup",
        db: Optional[Any] = None,
    ) -> Optional[str]:
        if self.provider not in ["google", "geoapify"] or not self.api_key:
            if getattr(settings, "OTP_MOCK_MODE", False) or getattr(settings, "TESTING", False):
                return "Simulated Dev City"
            return None

        try:
            if self.provider == "geoapify":
                url = f"https://api.geoapify.com/v1/geocode/reverse?lat={lat}&lon={lng}&apiKey={self.api_key}"
                async with self._client_ctx() as client:
                    response = await client.get(url)
                response.raise_for_status()
                data = response.json()
                features = data.get("features", [])
                if features:
                    city = features[0].get("properties", {}).get("city")
                    if city:
                        return city.lower()
                return None

            from services.maps_service import maps_service
            geo_res = await maps_service.reverse_geocode(lat, lng, event_type=event_type, db=db)
            if geo_res.city:
                return geo_res.city.lower()
            return None
        except Exception as e:
            logger.error(f"Error in reverse geocoding: {sanitize_log_message(e, self.api_key)}")
            return None

    async def forward_geocode(self, address: str) -> Optional[PlaceDetails]:
        """Resolve address text to validated coordinates using configured geocoding provider."""
        query = (address or "").strip()
        if len(query) < 2 or self.provider not in ["google", "geoapify"] or not self.api_key:
            return None
        try:
            if self.provider == "geoapify":
                url = "https://api.geoapify.com/v1/geocode/search"
                params = {"text": query, "apiKey": self.api_key, "filter": "countrycode:in", "limit": 1}
                async with self._client_ctx() as client:
                    response = await client.get(url, params=params)
                response.raise_for_status()
                features = (response.json() or {}).get("features") or []
                if not features:
                    return None
                props = features[0].get("properties") or {}
                coords = _is_valid_coord(props.get("lat"), props.get("lon"))
                if not coords:
                    return None
                return PlaceDetails(
                    place_id=str(props.get("place_id") or query),
                    formatted_address=str(props.get("formatted") or query),
                    lat=coords[0],
                    lng=coords[1],
                )

            url = "https://maps.googleapis.com/maps/api/geocode/json"
            params = {"address": query, "region": "in", "key": self.api_key}
            async with self._client_ctx() as client:
                response = await client.get(url, params=params)
            response.raise_for_status()
            data = response.json() or {}
            if str(data.get("status") or "").upper() != "OK":
                return None
            results = data.get("results") or []
            if not results:
                return None
            first = results[0]
            loc = (first.get("geometry") or {}).get("location") or {}
            coords = _is_valid_coord(loc.get("lat"), loc.get("lng"))
            if not coords:
                return None
            return PlaceDetails(
                place_id=str(first.get("place_id") or query),
                formatted_address=str(first.get("formatted_address") or query),
                lat=coords[0],
                lng=coords[1],
            )
        except Exception as e:
            logger.warning("Forward geocode failed for '%s': %s", query, sanitize_log_message(e, self.api_key))
            return None
