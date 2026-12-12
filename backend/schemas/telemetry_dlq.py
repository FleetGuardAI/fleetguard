"""
FleetGuard — Telemetry DLQ & Replay Pydantic Schemas
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


DLQFailureStage = Literal["SCHEMA", "UNMAPPED_DEVICE", "PHYSICS_SANITY", "TRANSIENT_ERROR"]
DLQStatus = Literal["QUARANTINED", "REPLAYED", "DISCARDED"]


class TelemetryDLQItemOut(BaseModel):
    id: str
    company_id: Optional[int] = None
    device_id: str
    external_event_key: str
    raw_payload: Dict[str, Any] = Field(default_factory=dict)
    failure_stage: str
    error_code: str
    error_detail: Optional[str] = None
    retry_count: int
    status: str
    occurred_at: Optional[datetime] = None
    received_at: datetime
    replayed_at: Optional[datetime] = None


class TelemetryDLQListResponse(BaseModel):
    items: List[TelemetryDLQItemOut] = Field(default_factory=list)
    total_count: int = 0


class DLQReplayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: Optional[str] = Field(default=None, max_length=128)
    limit: int = Field(default=100, ge=1, le=500)


class DLQReplayItemResult(BaseModel):
    dlq_id: str
    device_id: str
    status: str
    error_code: Optional[str] = None
    error_detail: Optional[str] = None


class DLQReplayResponse(BaseModel):
    attempted: int
    replayed_count: int
    failed_count: int
    results: List[DLQReplayItemResult] = Field(default_factory=list)


class RebuildProjectionsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_timestamp: datetime


class RebuildProjectionsResponse(BaseModel):
    vehicle_id: int
    company_id: int
    from_timestamp: datetime
    events_replayed: int
    current_latitude: Optional[float] = None
    current_longitude: Optional[float] = None
    current_fuel_level: Optional[float] = None
    last_location_at: Optional[datetime] = None
    last_fuel_event_at: Optional[datetime] = None
