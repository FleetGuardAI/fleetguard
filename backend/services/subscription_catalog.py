"""
FleetGuard — Centralized Subscription Plan & Feature Entitlement Catalog

Single source of truth for plan codes, per-truck INR pricing, GST percentage,
and audited backend feature entitlements. Both backend enforcement and customer-facing
plan UI consume this catalog so pricing and feature lists never drift.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.subscription_domain import SubscriptionPlan

# Canonical feature metadata (code -> audited label, category, minimum plan, description)
FEATURE_CATALOG: dict[str, dict[str, str]] = {
    # --- STARTER (₹299 / truck / month) ---
    "owner_dashboard": {
        "code": "owner_dashboard",
        "label": "Owner Dashboard & Alerts",
        "category": "Core Operations",
        "min_plan": "STARTER",
        "description": "Operational overview, active trip KPIs, and real-time operational notifications.",
    },
    "driver_mobile_app": {
        "code": "driver_mobile_app",
        "label": "Driver Mobile Application",
        "category": "Core Operations",
        "min_plan": "STARTER",
        "description": "Driver trip execution, start-trip verification selfie, expense capture, and POD submission.",
    },
    "fleet_management": {
        "code": "fleet_management",
        "label": "Vehicle Management",
        "category": "Core Operations",
        "min_plan": "STARTER",
        "description": "Vehicle registry, RC/Insurance/PUC/Fitness/Permit tracking, and driver assignment.",
    },
    "driver_management": {
        "code": "driver_management",
        "label": "Driver Management & KYC",
        "category": "Core Operations",
        "min_plan": "STARTER",
        "description": "Driver profiles, qualification records, Aadhaar/license verification, and fleet transfers.",
    },
    "trip_management": {
        "code": "trip_management",
        "label": "Trip Creation & Assignment",
        "category": "Core Operations",
        "min_plan": "STARTER",
        "description": "End-to-end trip lifecycle from scheduling and vehicle/driver assignment to completion.",
    },
    "dispatch_management": {
        "code": "dispatch_management",
        "label": "Dispatch & LR Generation",
        "category": "Core Operations",
        "min_plan": "STARTER",
        "description": "Dispatch execution with server-generated A4 Lorry Receipt (LR), Challan & Trip Sheet PDFs.",
    },
    "document_management": {
        "code": "document_management",
        "label": "Digital Documents & POD Uploads",
        "category": "Core Operations",
        "min_plan": "STARTER",
        "description": "Centralized trip document vault, POD photo & signature capture, versioning, and expiry alerts.",
    },
    "expense_management": {
        "code": "expense_management",
        "label": "Expense, Fuel & Settlement Recording",
        "category": "Core Operations",
        "min_plan": "STARTER",
        "description": "Basic trip expense, fuel entry, receipt capture, vendor/driver payout & settlement tracking.",
    },
    "basic_reports": {
        "code": "basic_reports",
        "label": "Basic Operational Reports",
        "category": "Analytics & Reporting",
        "min_plan": "STARTER",
        "description": "Executive summary KPIs, trip settlement sheets, and basic fleet/driver summaries.",
    },
    # --- GROWTH (₹599 / truck / month) ---
    "gps_tracking": {
        "code": "gps_tracking",
        "label": "Live GPS Tracking & Monitoring",
        "category": "Tracking & Hardware",
        "min_plan": "GROWTH",
        "description": "Real-time vehicle location map, GPS hardware assets, and manual location logging.",
    },
    "route_history": {
        "code": "route_history",
        "label": "Route History & Playback",
        "category": "Tracking & Hardware",
        "min_plan": "GROWTH",
        "description": "Historical GPS trip playback, route calculation, corridor monitoring, and live share links.",
    },
    "fuel_analytics": {
        "code": "fuel_analytics",
        "label": "Fuel & Mileage Analytics",
        "category": "Analytics & Reporting",
        "min_plan": "GROWTH",
        "description": "Fuel efficiency analytics, mileage comparisons, and automated drop/theft anomaly alerts.",
    },
    "maintenance_management": {
        "code": "maintenance_management",
        "label": "Maintenance & Tyre Management",
        "category": "Fleet Health",
        "min_plan": "GROWTH",
        "description": "Preventive service schedules, breakdown tickets, spare parts inventory, and tyre lifecycle.",
    },
    "advanced_reports": {
        "code": "advanced_reports",
        "label": "Advanced Financial & Fleet Reports",
        "category": "Analytics & Reporting",
        "min_plan": "GROWTH",
        "description": "Financial P&L, cashflow, compliance analytics, and multi-format PDF/XLSX/CSV exports.",
    },
    "team_management": {
        "code": "team_management",
        "label": "Role-Based Access & Team Management",
        "category": "Governance & Security",
        "min_plan": "GROWTH",
        "description": "Custom roles, granular RBAC permissions, user invitations, and company audit logs.",
    },
    # --- PRO (₹899 / truck / month) ---
    "custom_reports": {
        "code": "custom_reports",
        "label": "Custom Report Views & Schedules",
        "category": "Analytics & Reporting",
        "min_plan": "PRO",
        "description": "Saved custom report builder configurations, archived snapshots, and scheduled report runs.",
    },
    "multi_branch": {
        "code": "multi_branch",
        "label": "Multi-Branch & Department Structure",
        "category": "Governance & Security",
        "min_plan": "PRO",
        "description": "Multi-department & regional operational unit management with hierarchical controls.",
    },
    "operational_intelligence": {
        "code": "operational_intelligence",
        "label": "Trip Intelligence & AI Copilot",
        "category": "Intelligence & Automation",
        "min_plan": "PRO",
        "description": "Automated operational opportunity engine, pre-trip risk intelligence, AI Copilot & predictions.",
    },
    "third_party_integrations": {
        "code": "third_party_integrations",
        "label": "Telematics & ULIP Integrations",
        "category": "Integrations",
        "min_plan": "PRO",
        "description": "External GPS hardware webhook ingestion, Traccar/telematics sync, and ULIP Vahan/Sarathi/FASTag checks.",
    },
    "priority_support": {
        "code": "priority_support",
        "label": "Priority Support & Dedicated Onboarding",
        "category": "Support & Services",
        "min_plan": "PRO",
        "description": "Priority Super Admin support ticketing and guided onboarding assistance.",
    },
}

STARTER_FEATURES: list[str] = [
    "owner_dashboard",
    "driver_mobile_app",
    "fleet_management",
    "driver_management",
    "trip_management",
    "dispatch_management",
    "document_management",
    "expense_management",
    "basic_reports",
]

GROWTH_FEATURES: list[str] = STARTER_FEATURES + [
    "gps_tracking",
    "route_history",
    "fuel_analytics",
    "maintenance_management",
    "advanced_reports",
    "team_management",
]

PRO_FEATURES: list[str] = GROWTH_FEATURES + [
    "custom_reports",
    "multi_branch",
    "operational_intelligence",
    "third_party_integrations",
    "priority_support",
]

DEFAULT_PLANS: list[dict[str, Any]] = [
    {
        "plan_code": "STARTER",
        "name": "Starter",
        "tagline": "For small fleet operators digitizing dispatch, drivers, and documents.",
        "badge": None,
        "price_per_vehicle": Decimal("299.00"),
        "currency": "INR",
        "gst_percent": Decimal("18.00"),
        "recommended_min_vehicles": 1,
        "recommended_max_vehicles": 15,
        "feature_entitlements": STARTER_FEATURES,
        "feature_highlights": [
            "Owner web & mobile operational dashboard",
            "Driver mobile app with trip workflow & POD uploads",
            "Vehicle & driver management with KYC tracking",
            "Trip creation, dispatch & A4 LR PDF generation",
            "Digital document vault, basic expense & fuel recording",
            "Basic operational & settlement reports",
        ],
        "display_order": 1,
        "is_public": True,
        "is_active": True,
    },
    {
        "plan_code": "GROWTH",
        "name": "Growth",
        "tagline": "For growing transportation businesses needing live GPS, fuel & maintenance control.",
        "badge": "Most Popular",
        "price_per_vehicle": Decimal("599.00"),
        "currency": "INR",
        "gst_percent": Decimal("18.00"),
        "recommended_min_vehicles": 5,
        "recommended_max_vehicles": 50,
        "feature_entitlements": GROWTH_FEATURES,
        "feature_highlights": [
            "Everything in Starter",
            "Live GPS tracking & vehicle location monitoring",
            "Route history, playback & route optimization",
            "Fuel & mileage intelligence with anomaly alerts",
            "Preventive maintenance schedules, tyres & spare parts",
            "Advanced financial reports & Role-based team access",
        ],
        "display_order": 2,
        "is_public": True,
        "is_active": True,
    },
    {
        "plan_code": "PRO",
        "name": "Pro",
        "tagline": "For larger fleets demanding AI operational intelligence, custom reporting & integrations.",
        "badge": "Enterprise Intelligence",
        "price_per_vehicle": Decimal("899.00"),
        "currency": "INR",
        "gst_percent": Decimal("18.00"),
        "recommended_min_vehicles": 15,
        "recommended_max_vehicles": None,
        "feature_entitlements": PRO_FEATURES,
        "feature_highlights": [
            "Everything in Growth",
            "Trip Intelligence engine, AI Copilot & risk predictions",
            "Custom saved report builder & scheduled reports",
            "Multi-branch / department team governance",
            "Telematics webhooks & ULIP (Vahan/Sarathi/FASTag) integrations",
            "Priority support & dedicated onboarding",
        ],
        "display_order": 3,
        "is_public": True,
        "is_active": True,
    },
    {
        "plan_code": "LEGACY",
        "name": "Legacy Enterprise",
        "tagline": "Grandfathered access preserving all existing capabilities for pre-subscription companies.",
        "badge": "Grandfathered",
        "price_per_vehicle": Decimal("0.00"),
        "currency": "INR",
        "gst_percent": Decimal("18.00"),
        "recommended_min_vehicles": 1,
        "recommended_max_vehicles": None,
        "feature_entitlements": PRO_FEATURES,
        "feature_highlights": [
            "Full grandfathered platform capabilities",
            "Preserved access during SaaS plan transition",
        ],
        "display_order": 99,
        "is_public": False,
        "is_active": True,
    },
]

# Ordered comparison matrix rows consumed by public & upgrade comparison UI
PLAN_COMPARISON_SECTIONS: list[dict[str, Any]] = [
    {
        "section": "Core Fleet & Dispatch",
        "rows": [
            {"feature_code": "owner_dashboard", "label": "Owner Dashboard & Operational Alerts"},
            {"feature_code": "driver_mobile_app", "label": "Driver Mobile App & Trip Execution"},
            {"feature_code": "fleet_management", "label": "Vehicle Management & Compliance Docs"},
            {"feature_code": "driver_management", "label": "Driver Management & KYC Verification"},
            {"feature_code": "trip_management", "label": "Trip Creation, Assignment & Lifecycle"},
            {"feature_code": "dispatch_management", "label": "Dispatch & A4 Lorry Receipt (LR) PDFs"},
            {"feature_code": "document_management", "label": "Trip Document Vault & POD Uploads"},
            {"feature_code": "expense_management", "label": "Expense, Fuel & Settlement Recording"},
        ],
    },
    {
        "section": "Tracking, Fuel & Fleet Health",
        "rows": [
            {"feature_code": "gps_tracking", "label": "Live GPS Tracking & Vehicle Location Map"},
            {"feature_code": "route_history", "label": "Route History, Playback & Optimization"},
            {"feature_code": "fuel_analytics", "label": "Fuel & Mileage Anomaly Intelligence"},
            {"feature_code": "maintenance_management", "label": "Maintenance Schedules, Tyres & Inventory"},
        ],
    },
    {
        "section": "Reporting, Governance & Intelligence",
        "rows": [
            {"feature_code": "basic_reports", "label": "Basic Operational & Settlement Reports"},
            {"feature_code": "advanced_reports", "label": "Advanced P&L, Cashflow & Compliance Reports"},
            {"feature_code": "custom_reports", "label": "Custom Report Views & Scheduled Delivery"},
            {"feature_code": "team_management", "label": "Role-Based Access & Team Invitations"},
            {"feature_code": "multi_branch", "label": "Multi-Branch / Department Controls"},
            {"feature_code": "operational_intelligence", "label": "AI Copilot, Trip Intelligence & Predictions"},
            {"feature_code": "third_party_integrations", "label": "Telematics Webhooks & ULIP Integrations"},
            {"feature_code": "priority_support", "label": "Priority Support & Dedicated Onboarding"},
        ],
    },
]


def serialize_plan(plan: SubscriptionPlan) -> dict[str, Any]:
    return {
        "id": plan.id,
        "plan_code": plan.plan_code,
        "name": plan.name,
        "tagline": plan.tagline,
        "badge": plan.badge,
        "price_per_vehicle": float(plan.price_per_vehicle),
        "currency": plan.currency,
        "gst_percent": float(plan.gst_percent),
        "recommended_min_vehicles": plan.recommended_min_vehicles,
        "recommended_max_vehicles": plan.recommended_max_vehicles,
        "feature_entitlements": list(plan.feature_entitlements or []),
        "feature_highlights": list(plan.feature_highlights or []),
        "display_order": plan.display_order,
        "is_public": bool(plan.is_public),
        "is_active": bool(plan.is_active),
    }


def get_comparison_matrix() -> list[dict[str, Any]]:
    plan_sets = {
        p["plan_code"]: set(p["feature_entitlements"])
        for p in DEFAULT_PLANS
        if p["is_public"]
    }
    matrix = []
    for section in PLAN_COMPARISON_SECTIONS:
        rows = []
        for row in section["rows"]:
            code = row["feature_code"]
            rows.append(
                {
                    "feature_code": code,
                    "label": row["label"],
                    "starter": code in plan_sets.get("STARTER", set()),
                    "growth": code in plan_sets.get("GROWTH", set()),
                    "pro": code in plan_sets.get("PRO", set()),
                }
            )
        matrix.append({"section": section["section"], "rows": rows})
    return matrix


async def ensure_default_plans_seeded(db: AsyncSession) -> dict[str, SubscriptionPlan]:
    """Idempotently ensure Starter, Growth, Pro, and Legacy plans exist and stay synced."""
    existing_rows = (await db.execute(select(SubscriptionPlan))).scalars().all()
    by_code = {p.plan_code.upper(): p for p in existing_rows}
    changed = False
    for spec in DEFAULT_PLANS:
        code = spec["plan_code"]
        existing = by_code.get(code)
        if existing is None:
            plan = SubscriptionPlan(**spec)
            db.add(plan)
            by_code[code] = plan
            changed = True
        else:
            # Keep system catalog authoritative for public tiers while avoiding unnecessary writes
            for attr in (
                "name",
                "tagline",
                "badge",
                "price_per_vehicle",
                "currency",
                "gst_percent",
                "recommended_min_vehicles",
                "recommended_max_vehicles",
                "feature_entitlements",
                "feature_highlights",
                "display_order",
                "is_public",
            ):
                new_val = spec[attr]
                if getattr(existing, attr) != new_val:
                    setattr(existing, attr, new_val)
                    changed = True
    if changed:
        await db.flush()
    return by_code
