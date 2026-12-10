"""
FleetGuard — ULIP Pydantic Schemas
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class VehicleVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    force_refresh: bool = False


class DriverVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dl_number: str = Field(..., min_length=4, max_length=40)
    dob: str = Field(..., min_length=8, max_length=20)
    force_refresh: bool = False


class TollReconcileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lookback_hours: int = Field(default=24, ge=1, le=720)


class ULIPVerificationOut(BaseModel):
    id: str
    company_id: int
    source: Literal["VAHAN", "SARATHI"]
    entity_type: Literal["vehicle", "driver"]
    entity_id: int
    status: Literal["VALID", "EXPIRING_SOON", "EXPIRED", "MISMATCH"]
    verified_payload: Dict[str, Any] = Field(default_factory=dict)
    expires_at: Optional[datetime] = None
    fetched_at: datetime
    operational_event_id: Optional[str] = None
    cache_hit: bool = False


class FastagTollOut(BaseModel):
    id: str
    company_id: int
    vehicle_id: int
    trip_id: Optional[int] = None
    plaza_code: str
    plaza_name: str
    plaza_lat: Optional[float] = None
    plaza_lng: Optional[float] = None
    toll_amount_inr: float
    crossed_at: datetime
    external_txn_id: str
    reconciliation_status: Literal["MATCHED", "UNASSIGNED", "GHOST_TOLL"]
    operational_event_id: Optional[str] = None
    created_at: datetime


class FastagReconcileResponse(BaseModel):
    vehicle_id: int
    vehicle_reg: str
    lookback_hours: int
    new_transactions_count: int
    duplicate_skipped_count: int
    matched_count: int
    unassigned_count: int
    ghost_toll_count: int
    total_toll_inr: float
    transactions: List[FastagTollOut] = Field(default_factory=list)
