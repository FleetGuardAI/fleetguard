"""
FleetGuard — Copilot Schemas
Pydantic models for chat requests/responses, conversations, messages, and pagination.
"""

from datetime import datetime
from typing import Optional, Dict, Any, List, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from schemas.fleet_intelligence import CitationPointer


class CopilotContext(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    screen: Optional[str] = Field(None, max_length=100, description="The screen the user is currently viewing.")
    routeContext: Optional[str] = Field(None, max_length=200, description="Current frontend route path, e.g. /vehicles/12.")
    entity_type: Optional[Literal["trip", "vehicle", "driver", "fleet", "expense"]] = Field(
        None, description="The type of entity (e.g., 'trip', 'vehicle', 'fleet')."
    )
    entity_id: Optional[str] = Field(None, max_length=64, description="The specific ID of the entity.")


class CopilotChatRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    message: str = Field(..., min_length=1, max_length=4000, description="The user's message.")
    language: Optional[str] = Field("en", description="Preferred response language (en, hi)")
    conversation_id: Optional[str] = Field(None, max_length=64, description="An optional UUID to continue an existing conversation.")
    route_context: Optional[str] = Field(None, alias="routeContext", max_length=200, description="Current frontend route path, e.g. /vehicles/12.")
    context: Optional[CopilotContext] = Field(None, description="Optional context about what the user is currently viewing.")

    @field_validator("language", mode="before")
    @classmethod
    def validate_language(cls, v: Optional[str]) -> str:
        if not v:
            return "en"
        normalized = str(v).strip().lower().split("-")[0].split("_")[0]
        if normalized not in ("en", "hi"):
            raise ValueError("Unsupported language code. Allowed values: 'en', 'hi'.")
        return normalized


class LLMToolCallFunction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_]+$")
    arguments: str = Field(default="{}")


class LLMToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(..., min_length=1, max_length=128)
    type: Literal["function"] = "function"
    function: LLMToolCallFunction
    extra_content: Optional[Dict[str, Any]] = None


class LLMChatOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")
    role: Literal["assistant"] = "assistant"
    content: str = ""
    tool_calls: Optional[List[LLMToolCall]] = None


class CopilotChatResponse(BaseModel):
    message: str = Field(..., description="The grounded natural language response from Copilot.")
    conversation_id: str = Field(..., description="The canonical conversation ID to use for follow-ups.")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="Metadata such as tools used or data sources.")


class CreateConversationRequest(BaseModel):
    title: Optional[str] = Field(None, description="Optional title for the conversation.")


class UpdateConversationRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=255, description="Updated conversation title.")


class ConversationMessageOut(BaseModel):
    id: int
    conversation_id: str
    sequence_number: int
    role: str
    content: str
    name: Optional[str] = None
    tool_call_id: Optional[str] = None
    tool_calls: Optional[List[Dict[str, Any]]] = None
    message_metadata: Optional[Dict[str, Any]] = None
    created_at: datetime


class ConversationOut(BaseModel):
    id: str
    title: str
    summary: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    message_count: int = 0
    last_message_preview: Optional[str] = None


class ConversationListResponse(BaseModel):
    conversations: List[ConversationOut]
    total_count: int
    total: int = 0
    limit: int
    offset: int

    def __init__(self, **data):
        if "total" not in data and "total_count" in data:
            data["total"] = data["total_count"]
        elif "total_count" not in data and "total" in data:
            data["total_count"] = data["total"]
        super().__init__(**data)


class ConversationDetailResponse(BaseModel):
    conversation: ConversationOut
    messages: List[ConversationMessageOut]
    id: Optional[str] = None
    title: Optional[str] = None
    summary: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    def __init__(self, **data):
        super().__init__(**data)
        if self.conversation:
            if not self.id:
                self.id = self.conversation.id
            if not self.title:
                self.title = self.conversation.title
            if not self.summary:
                self.summary = self.conversation.summary
            if not self.created_at:
                self.created_at = self.conversation.created_at
            if not self.updated_at:
                self.updated_at = self.conversation.updated_at


class DeleteConversationResponse(BaseModel):
    success: bool = True
    message: str


class BriefingItem(BaseModel):
    id: str
    domain: Literal["fuel", "maintenance", "trip", "document"]
    severity: Literal["critical", "high", "medium"]
    estimated_inr_impact: Optional[float] = None
    urgency_score: float
    title: str
    summary: str
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    citations: List[CitationPointer] = Field(default_factory=list)
    suggested_copilot_prompt: str
    action_handoff: str
    follow_up_due: bool = False
    prior_resolution: Optional[Dict[str, Any]] = None
    resolution_context: Optional[Dict[str, Any]] = None


class MorningBriefingResponse(BaseModel):
    generated_at: datetime
    total_exceptions: int
    total_estimated_inr_at_risk: float
    suppressed_count: int = 0
    headline: str
    today_script: Optional[str] = None
    items: List[BriefingItem] = Field(default_factory=list)


class FindingResolutionUpsertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    finding_key: str = Field(..., min_length=1, max_length=160)
    domain: Literal["fuel", "maintenance", "trip", "document"]
    entity_type: Optional[str] = Field(None, max_length=32)
    entity_id: Optional[str] = Field(None, max_length=64)
    status: Literal["ACKNOWLEDGED", "SNOOZED", "RESOLVED"]
    reason_note: Optional[str] = Field(None, max_length=500)
    snooze_days: Optional[int] = Field(None, ge=1, le=90)

    @model_validator(mode="after")
    def _validate_snooze_days(self) -> "FindingResolutionUpsertRequest":
        if self.status == "SNOOZED" and self.snooze_days is None:
            raise ValueError("snooze_days (1-90) is required when status is SNOOZED.")
        return self


class FindingResolutionOut(BaseModel):
    id: str
    company_id: int
    finding_key: str
    domain: str
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    status: Literal["ACKNOWLEDGED", "SNOOZED", "RESOLVED"]
    reason_note: Optional[str] = None
    snooze_until: Optional[datetime] = None
    created_by: int
    created_at: datetime
    updated_at: datetime


class FindingResolutionListResponse(BaseModel):
    items: List[FindingResolutionOut] = Field(default_factory=list)
    total_count: int = 0


class DeleteFindingResolutionResponse(BaseModel):
    success: bool = True
    finding_key: str


class ReceiptExtractionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vehicle_reg_raw: Optional[str] = Field(None, max_length=64)
    amount_inr: Optional[float] = Field(None, gt=0, lt=500000)
    liters: Optional[float] = Field(None, gt=0, lt=2000)
    rate_per_liter: Optional[float] = Field(None, gt=0, lt=500)
    occurred_at: Optional[datetime] = None
    pump_name: Optional[str] = Field(None, max_length=120)
    bill_number: Optional[str] = Field(None, max_length=64)
    pump_city: Optional[str] = Field(None, max_length=120)
    pump_lat: Optional[float] = Field(None, ge=-90.0, le=90.0)
    pump_lng: Optional[float] = Field(None, ge=-180.0, le=180.0)
    odometer_km: Optional[int] = Field(None, ge=0)
    low_confidence_fields: List[str] = Field(default_factory=list)


class ReceiptDraftPayload(BaseModel):
    draft_id: str
    receipt_document_id: Optional[str] = None
    receipt_sha256: Optional[str] = None
    preview_url: Optional[str] = None
    vehicle_reg_raw: Optional[str] = None
    amount_inr: Optional[float] = None
    liters: Optional[float] = None
    rate_per_liter: Optional[float] = None
    occurred_at: Optional[datetime] = None
    pump_name: Optional[str] = None
    bill_number: Optional[str] = None
    pump_city: Optional[str] = None
    pump_lat: Optional[float] = None
    pump_lng: Optional[float] = None
    odometer_km: Optional[int] = None
    low_confidence_fields: List[str] = Field(default_factory=list)
    matched_vehicle_id: Optional[int] = None
    matched_vehicle_reg: Optional[str] = None
    warnings: List[str] = Field(default_factory=list)
    duplicate_warnings: List[str] = Field(default_factory=list)
    status: Literal["DRAFT", "LOGGED", "DISCARDED"] = "DRAFT"
    conversation_id: Optional[str] = None


class VoiceTranscribeResponse(BaseModel):
    transcript: str
    detected_language: str
    duration_sec: Optional[float] = None
