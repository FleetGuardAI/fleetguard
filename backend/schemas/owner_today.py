"""
FleetGuard — Owner Today Feed Pydantic Schemas
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

from services.settlement_slip_service import TripSettlementBreakdown


TodayCardType = Literal["FUEL_LEAK", "GPS_DROPOUT", "SETTLEMENT_READY", "COMPLIANCE_EXPIRY"]
TripStatusPill = Literal["On Time", "GPS Offline", "Stopped", "Bill Pending"]
ApprovalResolveDecision = Literal["APPROVE", "HOLD", "ACKNOWLEDGE"]


class TodaySummary(BaseModel):
    leaks_caught_mtd_inr: int = 0
    pending_count: int = 0
    active_trucks: int = 0
    total_trucks: int = 0
    briefing_audio_url: Optional[str] = None
    briefing_preview_text: str


class TodayActionCard(BaseModel):
    id: str
    card_type: TodayCardType
    title: str
    explanation: str
    rupee_impact: int = 0
    evidence_url: Optional[str] = None
    driver_phone: Optional[str] = None
    vehicle_id: Optional[int] = None
    doc_type: Optional[str] = None
    expiry_date: Optional[str] = None
    days_remaining: Optional[int] = None
    severity: Optional[str] = None


class ActiveTripPreview(BaseModel):
    trip_id: str
    vehicle_number: str
    route_label: str
    status_pill: TripStatusPill


class TodayFeedResponse(BaseModel):
    summary: TodaySummary
    action_cards: List[TodayActionCard] = Field(default_factory=list)
    active_trips_preview: List[ActiveTripPreview] = Field(default_factory=list)


class ApprovalResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: ApprovalResolveDecision


class ApprovalResolveResponse(BaseModel):
    status: str = "ok"
    id: str
    decision: ApprovalResolveDecision


class TripSettlementSlipResponse(BaseModel):
    breakdown: TripSettlementBreakdown
    whatsapp_text: str
