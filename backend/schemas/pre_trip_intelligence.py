"""
FleetGuard — Pre-Trip Intelligence Schemas

Pydantic models for the Pre-Trip intelligence evaluation API.
These are consumed identically by Owner Website and Owner App.
"""

from __future__ import annotations

from typing import Optional, List
from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
from enum import Enum


# ===========================================================================
# Enumerations
# ===========================================================================

class RecommendationDecision(str, Enum):
    TAKE = "TAKE"
    REVIEW = "REVIEW"
    AVOID = "AVOID"


class RiskLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class ConfidenceLevel(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INSUFFICIENT = "INSUFFICIENT"


class SuitabilityStatus(str, Enum):
    SUITABLE = "SUITABLE"
    MARGINAL = "MARGINAL"
    UNSUITABLE = "UNSUITABLE"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


class RecommendationOutcomeType(str, Enum):
    OUTPERFORMED = "OUTPERFORMED"
    MET_EXPECTATION = "MET_EXPECTATION"
    UNDERPERFORMED = "UNDERPERFORMED"
    LOSS = "LOSS"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


# ===========================================================================
# Sub-Models
# ===========================================================================

class Assumption(BaseModel):
    """A single assumption used in the intelligence calculation."""
    metric: str
    value: float
    unit: str
    source: str           # "vehicle_historical", "fleet_average", "system_default", "user_input"
    confidence: str       # HIGH / MEDIUM / LOW
    sample_size: Optional[int] = None


class RiskFactor(BaseModel):
    """A single factor contributing to trip risk."""
    factor: str
    severity: str         # LOW / MEDIUM / HIGH
    description: str


class RecommendationReason(BaseModel):
    """A single reason supporting or against the recommendation."""
    factor_type: str      # "positive" or "negative"
    description: str


class SuitabilityAssessment(BaseModel):
    """Vehicle or driver suitability evaluation."""
    status: SuitabilityStatus
    reasons: List[str] = Field(default_factory=list)


class CostComponent(BaseModel):
    """A single component of the expected cost breakdown."""
    category: str
    label: str
    amount: float
    source: str           # "calculated", "estimated", "default"
    currency: str = "INR"


# ===========================================================================
# Request
# ===========================================================================

class PreTripEvaluateRequest(BaseModel):
    """Request body for progressive pre-trip intelligence evaluation."""
    # Step 1: Locations (required to start routing)
    origin_location: Optional[str] = None
    destination_location: Optional[str] = None
    origin_lat: Optional[float] = None
    origin_lng: Optional[float] = None
    destination_lat: Optional[float] = None
    destination_lng: Optional[float] = None
    
    # Pre-calculated route info (if frontend already called /routes/calculate)
    route_distance_km: Optional[float] = None
    route_duration_hours: Optional[float] = None
    route_toll_estimate: Optional[float] = None
    route_polyline: Optional[str] = None
    
    # Step 2: Assignments (optional for initial evaluation)
    vehicle_id: Optional[int] = None
    driver_id: Optional[int] = None
    
    # Step 3: Timings & Financials
    planned_start_time: Optional[datetime] = None
    planned_end_time: Optional[datetime] = None
    revenue: Optional[float] = None
    cargo_weight: Optional[float] = None
    cargo_category: Optional[str] = "GENERAL"
    required_vehicle_class: Optional[str] = None
    required_driver_qualification: Optional[str] = None
    cargo_temperature_required: Optional[bool] = False
    
    # Legacy fields (optional now, mostly auto-derived)
    planned_distance: Optional[float] = None
    planned_cost: Optional[float] = None
    planned_fuel_liters: Optional[float] = None

# ===========================================================================
# Response
# ===========================================================================

class PreTripIntelligenceResponse(BaseModel):
    """
    Complete pre-trip intelligence evaluation.
    Consumed by both Owner Website and Owner App.
    """

    # --- Decision ---
    recommendation: RecommendationDecision
    recommendation_reasons: List[RecommendationReason] = Field(default_factory=list)

    # --- Route & Economics ---
    expected_distance: Optional[float] = None
    expected_duration_hours: Optional[float] = None
    route_polyline: Optional[str] = None
    
    expected_fuel_liters: Optional[float] = None
    expected_fuel_cost: Optional[float] = None
    expected_toll: Optional[float] = None
    expected_driver_cost: Optional[float] = None
    expected_other_cost: Optional[float] = None
    expected_total_cost: Optional[float] = None
    expected_revenue: Optional[float] = None
    expected_profit: Optional[float] = None
    expected_margin_pct: Optional[float] = None
    minimum_recommended_freight: Optional[float] = None
    has_backhaul_scheduled: Optional[bool] = None
    estimated_empty_return_cost: Optional[float] = None
    round_trip_breakeven_freight: Optional[float] = None

    # --- Cost Breakdown ---
    cost_breakdown: List[CostComponent] = Field(default_factory=list)

    # --- Risk & Confidence ---
    risk_level: RiskLevel = RiskLevel.MEDIUM
    risk_factors: List[RiskFactor] = Field(default_factory=list)
    confidence_level: ConfidenceLevel = ConfidenceLevel.INSUFFICIENT
    confidence_reasons: List[str] = Field(default_factory=list)

    # --- Suitability ---
    vehicle_suitability: Optional[SuitabilityAssessment] = None
    driver_suitability: Optional[SuitabilityAssessment] = None
    cargo_suitability: Optional[SuitabilityAssessment] = None
    qualification_suitability: Optional[SuitabilityAssessment] = None

    # --- Transparency ---
    assumptions: List[Assumption] = Field(default_factory=list)
    data_sources: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)

    # --- Versioning ---
    intelligence_version: str = "trip-intelligence-v1"
    calculated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AssetRecommendRequest(BaseModel):
    origin_lat: Optional[float] = None
    origin_lng: Optional[float] = None
    destination_lat: Optional[float] = None
    destination_lng: Optional[float] = None
    route_distance_km: Optional[float] = None
    planned_start_time: Optional[datetime] = None
    planned_end_time: Optional[datetime] = None
    cargo_weight: Optional[float] = None
    cargo_category: Optional[str] = "GENERAL"
    required_vehicle_class: Optional[str] = None
    required_driver_qualification: Optional[str] = None
    cargo_temperature_required: Optional[bool] = False


class VehicleRecommendationItem(BaseModel):
    vehicle_id: int
    registration_number: str
    vehicle_class: Optional[str] = None
    suitability_status: SuitabilityStatus
    score: float
    deadhead_km: Optional[float] = None
    estimated_mileage_kmpl: float
    estimated_fuel_cost: Optional[float] = None
    reasons: List[str] = Field(default_factory=list)


class DriverRecommendationItem(BaseModel):
    driver_id: int
    name: str
    driver_score: Optional[float] = None
    suitability_status: SuitabilityStatus
    score: float
    reasons: List[str] = Field(default_factory=list)


class AssetRecommendationResponse(BaseModel):
    vehicles: List[VehicleRecommendationItem] = Field(default_factory=list)
    drivers: List[DriverRecommendationItem] = Field(default_factory=list)


class CompanyIntelligenceSettingsSchema(BaseModel):
    take_margin_pct: float = Field(15.0, ge=0.0, le=90.0)
    review_margin_pct: float = Field(5.0, ge=-50.0, le=90.0)
    target_margin_pct: float = Field(10.0, ge=0.0, le=90.0)
    default_fuel_efficiency_kmpl: float = Field(4.0, gt=0.5, le=30.0)
    default_fuel_price_per_liter: float = Field(100.0, gt=1.0, le=500.0)
    default_toll_rate_per_km: float = Field(2.5, ge=0.0, le=100.0)
    default_operating_cost_per_km: float = Field(5.0, ge=0.0, le=200.0)
    default_driver_cost_per_day: float = Field(1500.0, ge=0.0, le=50000.0)
    default_avg_speed_kmph: float = Field(45.0, gt=5.0, le=120.0)
    fuel_variance_warning_pct: float = Field(8.0, ge=1.0, le=100.0)
    fuel_variance_critical_pct: float = Field(15.0, ge=1.0, le=100.0)
    duration_variance_warning_pct: float = Field(15.0, ge=1.0, le=200.0)
    duration_variance_critical_pct: float = Field(30.0, ge=1.0, le=200.0)
    distance_variance_warning_pct: float = Field(10.0, ge=1.0, le=100.0)
    cost_variance_warning_pct: float = Field(10.0, ge=1.0, le=100.0)
    profit_erosion_warning_pct: float = Field(20.0, ge=1.0, le=100.0)
    profit_erosion_critical_pct: float = Field(50.0, ge=1.0, le=100.0)
    enable_empty_return_analysis: bool = True
    enable_compliance_hard_block: bool = True

    model_config = ConfigDict(from_attributes=True)
