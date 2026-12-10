"""
FleetGuard — Proactive Morning Briefing & INR-Impact Exception Triage Service

Aggregates active daily exceptions across fuel, maintenance, trip operations, and
document expiry for a single tenant by reusing FleetIntelligenceEngine and
DocumentExpiryService with zero LLM cost and zero duplicate business logic.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.maintenance_domain import MaintenanceRecord, MaintenanceStatus
from schemas.copilot import BriefingItem, MorningBriefingResponse
from schemas.fleet_intelligence import (
    EvidenceGroundedFinding,
    FindingCategory,
    FindingSeverity,
    FuelEfficiencyAnalysis,
)
from services.document_expiry_service import DocumentExpiryService
from services.fleet_intelligence_engine import FleetIntelligenceEngine
from services.operational_memory_service import (
    evaluate_resolution_state,
    fetch_resolutions_by_keys,
)

_SEVERITY_MAP: Dict[str, str] = {
    FindingSeverity.CRITICAL.value: "critical",
    FindingSeverity.HIGH.value: "high",
    FindingSeverity.MEDIUM.value: "medium",
    FindingSeverity.LOW.value: "medium",
    FindingSeverity.INFO.value: "medium",
}

_SEVERITY_WEIGHT: Dict[str, float] = {
    "critical": 1000.0,
    "high": 500.0,
    "medium": 100.0,
}

_COPILOT_CONTEXT_ENTITY_TYPES = frozenset({"trip", "vehicle", "driver", "fleet", "expense"})


class _SessionUoWAdapter:
    """Allows MorningBriefingService to accept either an AsyncSession or UoW cleanly."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self._session = session


def _normalize_severity(raw: Any) -> str:
    val = raw.value if hasattr(raw, "value") else str(raw or "MEDIUM")
    return _SEVERITY_MAP.get(val.upper(), "medium")


def _normalize_context_entity_type(raw: Optional[str]) -> str:
    val = (raw or "fleet").strip().lower()
    if val in _COPILOT_CONTEXT_ENTITY_TYPES:
        return val
    return "fleet"


def _normalize_dashboard_route(route: Optional[str], domain: str) -> str:
    defaults = {
        "fuel": "/dashboard/expenses",
        "maintenance": "/dashboard/maintenance",
        "trip": "/dashboard/trips",
        "document": "/dashboard/documents",
    }
    if not route:
        return defaults.get(domain, "/dashboard")
    cleaned = route.strip()
    if cleaned.startswith("/dashboard"):
        return cleaned
    if cleaned.startswith("/"):
        return f"/dashboard{cleaned}"
    return defaults.get(domain, "/dashboard")


def _extract_days_from_text(text: str, pattern: str) -> float:
    m = re.search(pattern, text or "", re.IGNORECASE)
    if not m:
        return 0.0
    try:
        return float(m.group(1))
    except (TypeError, ValueError):
        return 0.0


def _format_inr(amount: Optional[float]) -> str:
    if amount is None or amount <= 0:
        return ""
    return f"₹{int(round(amount)):,}"


def _build_headline(total_exceptions: int, total_inr_at_risk: float) -> str:
    if total_exceptions == 0:
        return "All fleet operations nominal — no urgent exceptions requiring triage today."
    noun = "exception" if total_exceptions == 1 else "exceptions"
    if total_inr_at_risk > 0:
        return (
            f"{total_exceptions} priority {noun} detected today with "
            f"{_format_inr(total_inr_at_risk)} estimated ₹ impact at risk."
        )
    return f"{total_exceptions} operational {noun} requiring attention today."


class MorningBriefingService:
    """
    Computes tenant-scoped Morning Briefing items ranked by severity,
    INR financial impact, and overdue/expiry urgency.
    """

    def __init__(self, db: Any, company_id: int):
        if isinstance(db, AsyncSession) or (hasattr(db, "execute") and not hasattr(db, "repositories")):
            self.session: AsyncSession = db
            self.uow: Any = _SessionUoWAdapter(db)
        else:
            self.uow = db
            session = getattr(db, "session", None) or getattr(db, "_session", None)
            if session is None:
                raise RuntimeError("No active database session available in Unit of Work.")
            self.session = session
        self.company_id = int(company_id)

    async def _fetch_vehicle_maintenance_costs(self, vehicle_ids: set[int]) -> Dict[int, float]:
        """Batch-fetch estimated/latest maintenance cost per vehicle_id within the tenant."""
        if not vehicle_ids:
            return {}
        stmt = (
            select(MaintenanceRecord.vehicle_id, MaintenanceRecord.cost)
            .where(
                MaintenanceRecord.company_id == self.company_id,
                MaintenanceRecord.vehicle_id.in_(vehicle_ids),
                MaintenanceRecord.status != MaintenanceStatus.CANCELLED,
                MaintenanceRecord.cost.isnot(None),
                MaintenanceRecord.cost > 0,
            )
            .order_by(
                func.coalesce(
                    MaintenanceRecord.scheduled_date,
                    MaintenanceRecord.created_at,
                ).desc(),
                MaintenanceRecord.cost.desc(),
            )
        )
        rows = (await self.session.execute(stmt)).all()
        costs: Dict[int, float] = {}
        for vid, cost in rows:
            if vid is not None and int(vid) not in costs and cost is not None:
                costs[int(vid)] = round(float(cost), 2)
        return costs

    def _normalize_fuel_items(self, fuel_res: FuelEfficiencyAnalysis) -> List[BriefingItem]:
        metrics_by_vid = {vm.vehicle_id: vm for vm in fuel_res.vehicle_metrics}
        items: List[BriefingItem] = []

        for finding in fuel_res.findings:
            if finding.category == FindingCategory.DATA_QUALITY:
                continue

            severity = _normalize_severity(finding.severity)
            entity_type = _normalize_context_entity_type(finding.entity_type or "fleet")
            entity_id = finding.entity_id or "fleet"
            inr_impact: Optional[float] = None

            if finding.finding_id == "FIND-FUEL-SPEND-SURGE":
                prev_spend = float(fuel_res.previous_period_spend or 0.0)
                curr_spend = float(fuel_res.current_period_spend or 0.0)
                delta = curr_spend - prev_spend
                inr_impact = round(delta if delta > 0 else curr_spend, 2) if curr_spend > 0 else None
            elif finding.entity_id and str(finding.entity_id).isdigit():
                vm = metrics_by_vid.get(int(finding.entity_id))
                if vm and vm.expense_amount > 0:
                    pct = float(finding.deviation_percent or 0.0)
                    excess = vm.expense_amount * (pct / (100.0 + pct)) if pct > 0 else vm.expense_amount
                    inr_impact = round(excess, 2)

            dev_boost = min(abs(float(finding.deviation_percent or 0.0)), 100.0)
            inr_boost = min((inr_impact or 0.0) / 100.0, 450.0)
            urgency_score = round(_SEVERITY_WEIGHT[severity] + inr_boost + dev_boost, 2)

            subject = finding.entity_name or "our fleet"
            inr_text = _format_inr(inr_impact)
            prompt = (
                f"Investigate the {inr_text} fuel anomaly on {subject}"
                if inr_text
                else f"Investigate the fuel efficiency anomaly on {subject}"
            )

            items.append(
                BriefingItem(
                    id=f"fuel:{entity_id}:{finding.finding_id}",
                    domain="fuel",
                    severity=severity,
                    estimated_inr_impact=inr_impact,
                    urgency_score=urgency_score,
                    title=finding.title,
                    summary=finding.summary,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    citations=list(finding.citations or []),
                    suggested_copilot_prompt=prompt,
                    action_handoff=_normalize_dashboard_route(
                        finding.action_handoff.route if finding.action_handoff else None,
                        "fuel",
                    ),
                )
            )
        return items

    async def _normalize_maintenance_items(
        self, findings: List[EvidenceGroundedFinding]
    ) -> List[BriefingItem]:
        maint_findings = [f for f in findings if f.category == FindingCategory.MAINTENANCE]
        vehicle_ids = {
            int(f.entity_id)
            for f in maint_findings
            if f.entity_id and str(f.entity_id).isdigit()
        }
        costs_by_vid = await self._fetch_vehicle_maintenance_costs(vehicle_ids)

        items: List[BriefingItem] = []
        for finding in maint_findings:
            severity = _normalize_severity(finding.severity)
            entity_type = _normalize_context_entity_type(finding.entity_type or "vehicle")
            entity_id = finding.entity_id or finding.finding_id

            inr_impact: Optional[float] = None
            if finding.entity_id and str(finding.entity_id).isdigit():
                inr_impact = costs_by_vid.get(int(finding.entity_id))

            days_overdue = _extract_days_from_text(finding.summary, r"exceeded by (\d+)\s*days?")
            if days_overdue == 0.0 and "OVERDUE" in finding.finding_id:
                days_overdue = 7.0
            overdue_boost = 200.0 if "OVERDUE" in finding.finding_id else 50.0
            urgency_score = round(
                _SEVERITY_WEIGHT[severity]
                + overdue_boost
                + min((inr_impact or 0.0) / 100.0, 350.0)
                + min(days_overdue * 10.0, 150.0),
                2,
            )

            subject = finding.entity_name or f"vehicle {entity_id}"
            items.append(
                BriefingItem(
                    id=f"maintenance:{entity_id}:{finding.finding_id}",
                    domain="maintenance",
                    severity=severity,
                    estimated_inr_impact=inr_impact,
                    urgency_score=urgency_score,
                    title=finding.title,
                    summary=finding.summary,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    citations=list(finding.citations or []),
                    suggested_copilot_prompt=f"Inspect maintenance priority and service history for {subject}",
                    action_handoff=_normalize_dashboard_route(
                        finding.action_handoff.route if finding.action_handoff else None,
                        "maintenance",
                    ),
                )
            )
        return items

    def _normalize_trip_items(self, findings: List[EvidenceGroundedFinding]) -> List[BriefingItem]:
        items: List[BriefingItem] = []
        for finding in findings:
            severity = _normalize_severity(finding.severity)
            entity_type = _normalize_context_entity_type(finding.entity_type or "trip")
            entity_id = finding.entity_id or finding.finding_id

            delay_hours = _extract_days_from_text(
                finding.measured_value or finding.title,
                r"(\d+(?:\.\d+)?)\s*h(?:ours?)?",
            )
            urgency_score = round(
                _SEVERITY_WEIGHT[severity] + min(delay_hours * 15.0, 200.0),
                2,
            )

            subject = finding.entity_name or f"trip {entity_id}"
            route_hint = f"/dashboard/trips/{entity_id}" if str(entity_id).isdigit() else "/dashboard/trips"
            items.append(
                BriefingItem(
                    id=f"trip:{entity_id}:{finding.finding_id}",
                    domain="trip",
                    severity=severity,
                    estimated_inr_impact=None,
                    urgency_score=urgency_score,
                    title=finding.title,
                    summary=finding.summary,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    citations=list(finding.citations or []),
                    suggested_copilot_prompt=f"Analyze why {subject} is flagged and check its related evidence",
                    action_handoff=_normalize_dashboard_route(
                        finding.action_handoff.route if finding.action_handoff else route_hint,
                        "trip",
                    ),
                )
            )
        return items

    def _normalize_document_items(self, docs: List[Dict[str, Any]]) -> List[BriefingItem]:
        items: List[BriefingItem] = []
        for doc in docs:
            if doc.get("is_non_expiring"):
                continue
            ver_status = str(doc.get("verification_status") or "").upper()
            if ver_status == "REJECTED":
                continue

            days_rem = doc.get("days_remaining")
            if days_rem is None or int(days_rem) > 7:
                continue

            days_int = int(days_rem)
            if days_int < 0:
                severity = "critical"
                status_phrase = f"expired {abs(days_int)} day{'s' if abs(days_int) != 1 else ''} ago"
                time_boost = min(abs(days_int) * 15.0, 200.0)
            elif days_int == 0:
                severity = "critical"
                status_phrase = "expires today"
                time_boost = 150.0
            elif days_int <= 2:
                severity = "high"
                status_phrase = f"expires in {days_int} day{'s' if days_int != 1 else ''}"
                time_boost = float((7 - days_int) * 20.0)
            else:
                severity = "medium"
                status_phrase = f"expires in {days_int} days"
                time_boost = float((7 - days_int) * 15.0)

            urgency_score = round(_SEVERITY_WEIGHT[severity] + time_boost, 2)
            raw_target_type = str(doc.get("target_type") or "fleet")
            entity_type = _normalize_context_entity_type(raw_target_type)
            entity_id = str(doc.get("target_id") or doc.get("document_id") or "fleet")
            category = str(doc.get("category") or "DOCUMENT").upper()
            doc_name = doc.get("name") or category.replace("_", " ").title()
            expiry_iso = doc.get("expiry_date") or "upcoming deadline"

            items.append(
                BriefingItem(
                    id=f"document:{entity_id}:{category}:{doc.get('document_id')}",
                    domain="document",
                    severity=severity,
                    estimated_inr_impact=None,
                    urgency_score=urgency_score,
                    title=f"Document Compliance: {doc_name}",
                    summary=f"{doc_name} ({category.replace('_', ' ').title()}) {status_phrase} (due {expiry_iso}).",
                    entity_type=entity_type,
                    entity_id=entity_id,
                    citations=[],
                    suggested_copilot_prompt=f"Check compliance impact and expiring documents for {doc_name}",
                    action_handoff="/dashboard/documents",
                )
            )
        return items

    async def generate_briefing(self, limit: int = 5) -> MorningBriefingResponse:
        engine = FleetIntelligenceEngine(self.uow, self.company_id)

        fuel_res = await engine.analyze_fuel_efficiency(period_days=7, compare_previous=True)
        maint_res = await engine.get_maintenance_priorities(limit=20)
        trip_res = await engine.analyze_trip_performance(days=7, limit=20)
        docs = await DocumentExpiryService(self.session).collect_company_tracked_documents(
            self.company_id
        )

        all_items: List[BriefingItem] = []
        all_items.extend(self._normalize_fuel_items(fuel_res))
        all_items.extend(await self._normalize_maintenance_items(maint_res.findings))
        all_items.extend(self._normalize_trip_items(trip_res.findings))
        all_items.extend(self._normalize_document_items(docs))

        res_by_key = await fetch_resolutions_by_keys(
            session=self.session,
            company_id=self.company_id,
            finding_keys=[it.id for it in all_items],
        )

        now = datetime.now(timezone.utc)
        suppressed_count = 0
        active_items: List[BriefingItem] = []

        for item in all_items:
            res = res_by_key.get(item.id)
            if res is None:
                active_items.append(item)
                continue

            evaluated = evaluate_resolution_state(res, now=now, wrap_for_llm=False)
            if evaluated["state"] == "suppressed":
                suppressed_count += 1
                continue
            if evaluated["state"] == "follow_up_due":
                item.follow_up_due = True
                item.prior_resolution = evaluated["prior_resolution"]
                item.urgency_score = round(item.urgency_score + 300.0, 2)
            elif evaluated["state"] == "acknowledged":
                item.resolution_context = evaluated["resolution_context"]
            active_items.append(item)

        active_items.sort(
            key=lambda it: (
                -it.urgency_score,
                -(it.estimated_inr_impact or 0.0),
                it.id,
            )
        )

        total_exceptions = len(active_items)
        total_inr_at_risk = round(
            sum(it.estimated_inr_impact for it in active_items if it.estimated_inr_impact is not None),
            2,
        )
        top_items = active_items[:limit]

        return MorningBriefingResponse(
            generated_at=now,
            total_exceptions=total_exceptions,
            total_estimated_inr_at_risk=total_inr_at_risk,
            suppressed_count=suppressed_count,
            headline=_build_headline(total_exceptions, total_inr_at_risk),
            items=top_items,
        )
