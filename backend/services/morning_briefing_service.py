"""
FleetGuard — Proactive Morning Briefing & INR-Impact Exception Triage Service

Aggregates active daily exceptions across fuel, maintenance, trip operations, and
document expiry for a single tenant by reusing FleetIntelligenceEngine and
DocumentExpiryService with zero LLM cost and zero duplicate business logic.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.approval_queue import CopilotApprovalQueueItem
from models.compliance_alert import ComplianceAlert
from models.driver_domain import Driver
from models.maintenance_domain import MaintenanceRecord, MaintenanceStatus
from models.operational_event import OperationalEvent
from models.ulip import ULIPVerificationRecord
from models.vehicle_domain import Vehicle
from schemas.copilot import BriefingItem, MorningBriefingResponse
from schemas.fleet_intelligence import (
    CitationPointer,
    EvidenceGroundedFinding,
    FindingCategory,
    FindingSeverity,
    FuelEfficiencyAnalysis,
)
from schemas.owner_today import TodayFeedResponse
from services.compliance_alert_service import (
    COMPLIANCE_DOC_MAP,
    build_urgent_compliance_hinglish_mention,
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


_PLATE_PATTERN = re.compile(
    r"\b([A-Za-z]{2})[-\s]?(\d{1,2})[-\s]?([A-Za-z]{1,3})[-\s]?(\d{3,4})\b"
)


def normalize_text_for_indian_tts(text: str) -> str:
    """
    Deterministically normalize Indian currency symbols, vehicle registration
    plates, and punctuation so OpenAI TTS pronounces Hinglish clearly:
      - '₹4,850' -> '4,850 rupaye'
      - 'HR55 AB 1422' / 'HR55AB1422' -> 'H R 55, A B 14 22'
      - '→' -> 'se', '•' -> ','
    """
    if not text:
        return ""

    out = str(text)
    out = out.replace("→", " se ").replace("•", ",")
    out = re.sub(r"₹\s*([0-9][0-9,]*)", r"\1 rupaye", out)

    def _format_plate(match: re.Match[str]) -> str:
        state = " ".join(match.group(1).upper())
        rto = match.group(2)
        series = " ".join(match.group(3).upper())
        num = match.group(4)
        num_spoken = f"{num[:2]} {num[2:]}" if len(num) == 4 else num
        return f"{state} {rto}, {series} {num_spoken}"

    out = _PLATE_PATTERN.sub(_format_plate, out)
    out = re.sub(r"\s+,", ",", out)
    out = re.sub(r"\s{2,}", " ", out)
    return out.strip()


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

    async def _collect_ulip_compliance_items(self) -> List[BriefingItem]:
        now = datetime.now(timezone.utc)
        cutoff = now + timedelta(days=15)
        rows = (
            await self.session.execute(
                select(ULIPVerificationRecord)
                .where(ULIPVerificationRecord.company_id == self.company_id)
                .order_by(ULIPVerificationRecord.fetched_at.desc())
            )
        ).scalars().all()

        latest_by_target: Dict[tuple[str, str, int], ULIPVerificationRecord] = {}
        for r in rows:
            key = (r.source, r.entity_type, r.entity_id)
            if key not in latest_by_target:
                latest_by_target[key] = r

        flagged = []
        for rec in latest_by_target.values():
            st = (rec.status or "").upper()
            if st not in ("EXPIRED", "EXPIRING_SOON"):
                continue
            exp_dt = rec.expires_at
            if exp_dt is not None and exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            if st == "EXPIRING_SOON" and exp_dt is not None and exp_dt > cutoff:
                continue
            flagged.append((rec, exp_dt))

        if not flagged:
            return []

        veh_ids = {rec.entity_id for rec, _ in flagged if rec.entity_type == "vehicle"}
        drv_ids = {rec.entity_id for rec, _ in flagged if rec.entity_type == "driver"}
        ev_ids = {rec.operational_event_id for rec, _ in flagged if rec.operational_event_id}

        veh_names: Dict[int, str] = {}
        if veh_ids:
            v_rows = (
                await self.session.execute(
                    select(Vehicle.id, Vehicle.registration_number).where(
                        Vehicle.company_id == self.company_id,
                        Vehicle.id.in_(veh_ids),
                    )
                )
            ).all()
            veh_names = {int(vid): reg for vid, reg in v_rows}

        drv_names: Dict[int, str] = {}
        if drv_ids:
            d_rows = (
                await self.session.execute(
                    select(Driver.id, Driver.name).where(
                        Driver.company_id == self.company_id,
                        Driver.id.in_(drv_ids),
                    )
                )
            ).all()
            drv_names = {int(did): name for did, name in d_rows}

        events_by_id: Dict[Any, Any] = {}
        if ev_ids:
            ev_rows = (
                await self.session.execute(
                    select(
                        OperationalEvent.id,
                        OperationalEvent.event_type,
                        OperationalEvent.occurred_at,
                        OperationalEvent.verification_status,
                    ).where(
                        OperationalEvent.company_id == self.company_id,
                        OperationalEvent.id.in_(ev_ids),
                    )
                )
            ).all()
            events_by_id = {r.id: r for r in ev_rows}

        items: List[BriefingItem] = []
        for rec, exp_dt in flagged:
            if exp_dt is not None:
                days_int = (exp_dt.date() - now.date()).days
                expiry_iso = exp_dt.date().isoformat()
            else:
                days_int = -1 if rec.status == "EXPIRED" else 7
                expiry_iso = "expired" if days_int < 0 else "within 15 days"

            if rec.status == "EXPIRED" or days_int < 0:
                severity = "critical"
                status_phrase = (
                    f"expired {abs(days_int)} day{'s' if abs(days_int) != 1 else ''} ago"
                    if exp_dt is not None
                    else "is expired"
                )
                time_boost = min(abs(days_int) * 15.0, 200.0)
            elif days_int == 0:
                severity = "critical"
                status_phrase = "expires today"
                time_boost = 150.0
            elif days_int <= 2:
                severity = "high"
                status_phrase = f"expires in {days_int} day{'s' if days_int != 1 else ''}"
                time_boost = float((15 - days_int) * 15.0)
            else:
                severity = "medium"
                status_phrase = f"expires in {days_int} days"
                time_boost = float(max(0, 15 - days_int) * 10.0)

            urgency_score = round(_SEVERITY_WEIGHT[severity] + time_boost, 2)
            subject = (
                veh_names.get(rec.entity_id, f"Vehicle #{rec.entity_id}")
                if rec.entity_type == "vehicle"
                else drv_names.get(rec.entity_id, f"Driver #{rec.entity_id}")
            )
            citations: List[CitationPointer] = []
            ev = events_by_id.get(rec.operational_event_id)
            if ev is not None:
                citations.append(
                    CitationPointer(
                        event_id=str(ev.id),
                        event_type=str(
                            ev.event_type.value if hasattr(ev.event_type, "value") else ev.event_type
                        ),
                        occurred_at=ev.occurred_at,
                        verification_status=str(
                            ev.verification_status.value
                            if hasattr(ev.verification_status, "value")
                            else ev.verification_status
                        ),
                        label=f"{rec.source} · {subject}"[:48],
                    )
                )

            items.append(
                BriefingItem(
                    id=f"document:ulip:{rec.source}:{rec.entity_type}:{rec.entity_id}",
                    domain="document",
                    severity=severity,
                    estimated_inr_impact=None,
                    urgency_score=urgency_score,
                    title=f"ULIP {rec.source} Compliance: {subject}",
                    summary=f"{subject} {rec.source} compliance {status_phrase} (due {expiry_iso}).",
                    entity_type="vehicle" if rec.entity_type == "vehicle" else "driver",
                    entity_id=str(rec.entity_id),
                    citations=citations,
                    suggested_copilot_prompt=(
                        f"Check ULIP {rec.source} compliance and toll history for {subject}"
                    ),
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
        all_items.extend(await self._collect_ulip_compliance_items())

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

        headline = _build_headline(total_exceptions, total_inr_at_risk)
        open_urgent_alerts = (
            await self.session.execute(
                select(ComplianceAlert).where(
                    ComplianceAlert.org_id == self.company_id,
                    ComplianceAlert.status.in_(("URGENT", "EXPIRED")),
                )
            )
        ).scalars().all()
        compliance_mention = build_urgent_compliance_hinglish_mention(open_urgent_alerts)
        if compliance_mention:
            headline = f"{headline} {compliance_mention}"

        return MorningBriefingResponse(
            generated_at=now,
            total_exceptions=total_exceptions,
            total_estimated_inr_at_risk=total_inr_at_risk,
            suppressed_count=suppressed_count,
            headline=headline,
            items=top_items,
        )

    async def count_pending_approvals(self) -> int:
        stmt = select(func.count(CopilotApprovalQueueItem.id)).where(
            CopilotApprovalQueueItem.company_id == self.company_id,
            CopilotApprovalQueueItem.status == "PENDING",
        )
        return int((await self.session.execute(stmt)).scalar_one() or 0)

    @staticmethod
    def build_audio_script(
        briefing: MorningBriefingResponse,
        pending_approvals_count: int,
        lang: Literal["hinglish", "en"] = "hinglish",
    ) -> str:
        """
        Deterministically builds a concise (~60-75 word) spoken morning briefing
        strictly from verified MorningBriefingResponse items and pending queue count.
        Zero LLM generation — never invents rupee figures or vehicle plates.
        """
        pending = max(0, int(pending_approvals_count or 0))
        top_items = list(briefing.items[:3])
        total = int(briefing.total_exceptions or len(top_items))

        def _compact_item_phrase(item: BriefingItem, max_words: int = 12) -> str:
            raw = " ".join((item.summary or item.title or "").strip().split()).rstrip(".")
            words = raw.split()
            if len(words) > max_words:
                raw = " ".join(words[:max_words]).rstrip(",;:")
            if item.estimated_inr_impact and item.estimated_inr_impact > 0:
                inr_str = _format_inr(item.estimated_inr_impact)
                if inr_str and inr_str not in raw and "₹" not in raw:
                    raw = f"{raw} ({inr_str})"
            return raw

        if lang == "en":
            if total == 0 and pending == 0:
                return (
                    "Good morning. All fleet operations look nominal today with no urgent "
                    "alerts or pending approvals."
                )
            parts: List[str] = []
            if total > 0:
                noun = "update" if total == 1 else "updates"
                parts.append(f"Good morning. You have {total} priority fleet {noun} today.")
            else:
                parts.append("Good morning. There are no urgent fleet exceptions today.")

            ordinals_en = ("First", "Second", "Third")
            for idx, item in enumerate(top_items):
                parts.append(f"{ordinals_en[idx]}: {_compact_item_phrase(item)}.")

            if pending == 1:
                parts.append("1 driver bill is pending approval.")
            elif pending > 1:
                parts.append(f"{pending} driver bills are pending approval.")
            return " ".join(parts)

        # Default: Hinglish
        if total == 0 and pending == 0:
            return (
                "Good morning. Aaj aapke fleet mein sab kuch normal hai. "
                "Koi urgent alert ya pending driver bill nahi hai."
            )

        parts = []
        if total > 0:
            parts.append(f"Good morning. Aaj aapke fleet mein {total} zaroori updates hain.")
        else:
            parts.append("Good morning. Aaj aapke fleet mein koi urgent alert nahi hai.")

        ordinals_hi = ("Pehla", "Doosra", "Teesra")
        for idx, item in enumerate(top_items):
            parts.append(f"{ordinals_hi[idx]}: {_compact_item_phrase(item)}.")

        if pending == 1:
            parts.append("Saath hi 1 driver bill approval ke liye pending hai.")
        elif pending > 1:
            parts.append(f"Saath hi {pending} driver bills approval ke liye pending hain.")
        return " ".join(parts)

    @staticmethod
    def build_today_audio_script(
        today_feed: TodayFeedResponse,
        lang: Literal["hinglish", "en"] = "hinglish",
    ) -> str:
        """
        Deterministically builds a ~30-35 second (<= ~90 words) spoken morning
        briefing directly from `TodayFeedResponse` (`OwnerTodayService`):
          1. Active vs. total trucks fleet pulse
          2. Leaks caught MTD (if > 0)
          3. Top 3 action cards (FUEL_LEAK, GPS_DROPOUT, SETTLEMENT_READY)
          4. All-clear message when no pending cards exist
        """
        summary = today_feed.summary
        active = max(0, int(summary.active_trucks or 0))
        total = max(0, int(summary.total_trucks or 0))
        leaks_mtd = max(0, int(summary.leaks_caught_mtd_inr or 0))

        priority_order = {
            "FUEL_LEAK": 0,
            "COMPLIANCE_EXPIRY": 1,
            "GPS_DROPOUT": 2,
            "SETTLEMENT_READY": 3,
        }
        top_cards = sorted(
            list(today_feed.action_cards or []),
            key=lambda c: (-int(c.rupee_impact or 0), priority_order.get(c.card_type, 9)),
        )[:3]

        urgent_compliance_cards = [
            c
            for c in (today_feed.action_cards or [])
            if c.card_type == "COMPLIANCE_EXPIRY"
            and ((c.days_remaining is not None and c.days_remaining <= 3) or c.severity in ("CRITICAL", "HIGH"))
        ]
        compliance_mention = build_urgent_compliance_hinglish_mention(urgent_compliance_cards)

        def _extract_plate(title: str) -> str:
            head = (title or "").split("•", 1)[0].strip()
            return head or "Ek gaadi"

        parts: List[str] = []
        if lang == "en":
            if total > 0:
                parts.append(
                    f"Good morning. {active} of your {total} trucks are running today."
                )
            else:
                parts.append("Good morning.")

            if leaks_mtd > 0:
                parts.append(
                    f"You have stopped ₹{leaks_mtd:,} in cash leaks this month."
                )

            if urgent_compliance_cards:
                parts.append(
                    f"{len(urgent_compliance_cards)} compliance document(s) require immediate renewal."
                )

            if not top_cards:
                parts.append(
                    "There are no pending bills or leak alerts today. All trucks are running normally."
                )
                return " ".join(parts)

            for card in top_cards:
                plate = _extract_plate(card.title)
                if card.card_type == "FUEL_LEAK":
                    if card.rupee_impact > 0:
                        parts.append(
                            f"{plate} has a ₹{card.rupee_impact:,} fuel bill flagged to hold."
                        )
                    else:
                        parts.append(f"{plate} has a diesel bill awaiting review.")
                elif card.card_type == "COMPLIANCE_EXPIRY":
                    parts.append(card.explanation or f"{card.title} requires renewal.")
                elif card.card_type == "GPS_DROPOUT":
                    parts.append(f"{plate} GPS signal is offline or truck is stopped.")
                else:
                    if card.rupee_impact > 0:
                        parts.append(
                            f"{plate} trip is complete with ₹{card.rupee_impact:,} ready for khata settlement."
                        )
                    else:
                        parts.append(f"{plate} trip is ready for khata settlement.")
            return " ".join(parts)

        # Default: Hinglish
        if total > 0:
            parts.append(
                f"Namaste! Aaj aapki {total} mein se {active} gaadiyaan chal rahi hain."
            )
        else:
            parts.append("Namaste!")

        if leaks_mtd > 0:
            parts.append(
                f"Is mahine ab tak ₹{leaks_mtd:,} ka leakage roka gaya hai."
            )

        if compliance_mention:
            parts.append(compliance_mention)

        if not top_cards:
            parts.append(
                "Aaj koi pending bill ya cash leak alert nahi hai. Sab gaadiyaan normal chal rahi hain."
            )
            return " ".join(parts)

        for card in top_cards:
            plate = _extract_plate(card.title)
            if card.card_type == "FUEL_LEAK":
                if card.rupee_impact > 0:
                    parts.append(
                        f"{plate} par ₹{card.rupee_impact:,} ka extra diesel bill hold ke liye ready hai."
                    )
                else:
                    parts.append(
                        f"{plate} par ek diesel bill review ke liye ready hai."
                    )
            elif card.card_type == "COMPLIANCE_EXPIRY":
                doc_label = COMPLIANCE_DOC_MAP.get(
                    (card.doc_type or "").upper(),
                    (None, None, "document"),
                )[2]
                if card.days_remaining is not None and card.days_remaining < 0:
                    parts.append(f"{plate} ka {doc_label} expire ho chuka hai, turant renew karein.")
                else:
                    parts.append(f"{plate} ka {doc_label} jaldi expire hone wala hai.")
            elif card.card_type == "GPS_DROPOUT":
                title_lower = (card.title or "").lower()
                exp_lower = (card.explanation or "").lower()
                if "stopped" in title_lower or "not moved" in exp_lower:
                    parts.append(f"{plate} kaafi der se ek jagah ruki hui hai.")
                else:
                    parts.append(f"{plate} ka GPS signal band hai ya gaadi ruki hui hai.")
            else:
                if card.rupee_impact > 0:
                    parts.append(
                        f"{plate} ka ₹{card.rupee_impact:,} ka trip khata settlement approval ke liye ready hai."
                    )
                else:
                    parts.append(
                        f"{plate} ka trip khata settlement approval ke liye ready hai."
                    )
        return " ".join(parts)
