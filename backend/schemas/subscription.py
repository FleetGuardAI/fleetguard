"""
FleetGuard — Subscription, Plan Request & Provisioning Pydantic Schemas
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


_PHONE_RE = re.compile(r"^\+?[0-9\-\s]{8,20}$")


class SubscriptionPlanOut(BaseModel):
    id: int
    plan_code: str
    name: str
    tagline: Optional[str] = None
    badge: Optional[str] = None
    price_per_vehicle: float
    currency: str
    gst_percent: float
    recommended_min_vehicles: int
    recommended_max_vehicles: Optional[int] = None
    feature_entitlements: list[str]
    feature_highlights: list[str]
    display_order: int
    is_public: bool
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class PlansCatalogResponse(BaseModel):
    plans: list[SubscriptionPlanOut]
    comparison_sections: list[dict[str, Any]]
    feature_catalog: dict[str, dict[str, str]]


class PricingEstimateRequest(BaseModel):
    plan_code: str = Field(..., min_length=2, max_length=50)
    vehicle_count: int = Field(..., ge=1, le=50000)


class PricingEstimateResponse(BaseModel):
    plan_code: str
    plan_name: str
    price_per_vehicle: float
    vehicle_count: int
    monthly_subtotal: float
    gst_percent: float
    gst_amount: float
    total_with_gst: float
    currency: str = "INR"


class SubscriptionRequestCreate(BaseModel):
    plan_code: str = Field(..., min_length=2, max_length=50)
    company_name: str = Field(..., min_length=2, max_length=255)
    contact_person_name: str = Field(..., min_length=2, max_length=255)
    email: EmailStr
    phone_number: str = Field(..., min_length=8, max_length=25)
    city: str = Field(..., min_length=2, max_length=120)
    state: str = Field(..., min_length=2, max_length=120)
    country: str = Field(default="India", min_length=2, max_length=120)
    requested_vehicle_quantity: int = Field(..., ge=1, le=50000)
    additional_requirements: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("company_name", "contact_person_name", "city", "state", "country")
    @classmethod
    def strip_required_text(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Must contain at least 2 non-whitespace characters.")
        return cleaned

    @field_validator("phone_number")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        cleaned = v.strip()
        digits = re.sub(r"\D", "", cleaned)
        if not _PHONE_RE.match(cleaned) or len(digits) < 10 or len(digits) > 15:
            raise ValueError("Enter a valid mobile number with 10 to 15 digits.")
        return cleaned

    @field_validator("plan_code")
    @classmethod
    def normalize_plan_code(cls, v: str) -> str:
        return v.strip().upper()


class SubscriptionRequestOut(BaseModel):
    id: int
    request_id: str
    company_name: str
    contact_person_name: str
    email: str
    phone_number: str
    city: str
    state: str
    country: str
    plan_id: int
    plan_code: str
    plan_name: Optional[str] = None
    price_per_truck: float
    requested_vehicle_quantity: int
    estimated_monthly_amount: float
    gst_percent: float = 18.0
    estimated_gst_amount: float = 0.0
    estimated_total_with_gst: float = 0.0
    additional_requirements: Optional[str] = None
    request_status: str
    created_company_id: Optional[int] = None
    admin_notes: Optional[str] = None
    processed_at: Optional[datetime] = None
    google_sheet_sync_status: str
    google_sheet_row_number: Optional[int] = None
    google_sheet_sync_attempts: int
    google_sheet_last_error: Optional[str] = None
    google_sheet_last_synced_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class SubscriptionRequestStatusUpdate(BaseModel):
    request_status: Literal["PENDING", "UNDER_REVIEW", "APPROVED", "REJECTED", "PROVISIONED"]
    admin_notes: Optional[str] = Field(default=None, max_length=2000)


class AdminProvisionCompanyRequest(BaseModel):
    company_name: str = Field(..., min_length=2, max_length=255)
    contact_person_name: str = Field(..., min_length=2, max_length=255)
    email: EmailStr
    mobile_number: str = Field(..., min_length=8, max_length=25)
    business_address: Optional[str] = Field(default=None, max_length=1000)
    city: str = Field(..., min_length=2, max_length=120)
    state: str = Field(..., min_length=2, max_length=120)
    country: str = Field(default="India", min_length=2, max_length=120)

    plan_code: str = Field(..., min_length=2, max_length=50)
    vehicle_limit: int = Field(..., ge=1, le=50000)
    subscription_status: Literal["ACTIVE", "TRIAL", "SUSPENDED", "EXPIRED"] = "ACTIVE"
    start_date: Optional[datetime] = None
    expiry_date: Optional[datetime] = None
    admin_notes: Optional[str] = Field(default=None, max_length=2000)
    request_id: Optional[str] = Field(default=None, max_length=40)

    @field_validator("mobile_number")
    @classmethod
    def validate_mobile(cls, v: str) -> str:
        cleaned = v.strip()
        digits = re.sub(r"\D", "", cleaned)
        if not _PHONE_RE.match(cleaned) or len(digits) < 10 or len(digits) > 15:
            raise ValueError("Enter a valid mobile number with 10 to 15 digits.")
        return cleaned

    @field_validator("plan_code")
    @classmethod
    def norm_plan(cls, v: str) -> str:
        return v.strip().upper()


class AdminUpdateCompanySubscriptionRequest(BaseModel):
    plan_code: Optional[str] = Field(default=None, min_length=2, max_length=50)
    vehicle_limit: Optional[int] = Field(default=None, ge=1, le=50000)
    subscription_status: Optional[Literal["ACTIVE", "TRIAL", "SUSPENDED", "EXPIRED"]] = None
    start_date: Optional[datetime] = None
    expiry_date: Optional[datetime] = None
    clear_expiry_date: bool = False
    admin_notes: Optional[str] = Field(default=None, max_length=2000)
    change_reason: Optional[str] = Field(default=None, max_length=500)

    @field_validator("plan_code")
    @classmethod
    def norm_plan(cls, v: Optional[str]) -> Optional[str]:
        return v.strip().upper() if v is not None else None


class AdminProvisionCompanyResponse(BaseModel):
    company_id: int
    company_name: str
    company_status: str
    admin_user_id: int
    admin_email: str
    admin_mobile_number: str
    admin_account_status: str
    plan_code: str
    plan_name: str
    vehicle_limit: int
    monthly_amount: float
    subscription_status: str
    onboarding_url: str
    onboarding_expires_at: datetime
    linked_request_id: Optional[str] = None
    google_sheet_sync_status: Optional[str] = None
    message: str


class MySubscriptionResponse(BaseModel):
    company_id: int
    company_name: str
    company_status: str
    plan_id: int
    plan_code: str
    plan_name: str
    price_per_vehicle: float
    currency: str
    gst_percent: float
    monthly_amount: float
    vehicle_limit: int
    active_vehicles: int
    total_vehicles: int
    is_over_limit: bool
    subscription_status: str
    effective_status: str
    start_date: Optional[datetime] = None
    expiry_date: Optional[datetime] = None
    entitlements: list[str]
    all_features: dict[str, dict[str, str]]
    locked_features: list[dict[str, str]]
    role: Optional[str] = None
    role_name: Optional[str] = None
    permissions: list[str] = Field(default_factory=list)
    is_grandfathered: bool = False
