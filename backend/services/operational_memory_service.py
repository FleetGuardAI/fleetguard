"""
FleetGuard — Operational Memory Helpers

Shared tenant-scoped resolution lookup, suppression/follow-up evaluation,
and prompt-injection-safe wrapping for Copilot intelligence tool outputs.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.operational_memory import FindingResolution

_DELIMITER_ESCAPE_RE = re.compile(r"<(/?)untrusted_fleet_data\b", re.IGNORECASE)

_CATEGORY_TO_DOMAIN: Dict[str, str] = {
    "FUEL_EFFICIENCY": "fuel",
    "MAINTENANCE": "maintenance",
    "TRIP_OPERATIONS": "trip",
}


def wrap_untrusted_note(note: Optional[str]) -> Optional[str]:
    """Wrap user-entered resolution reason_note inside <untrusted_fleet_data> delimiters."""
    if note is None:
        return None
    raw = str(note).strip()
    if not raw:
        return None
    escaped = _DELIMITER_ESCAPE_RE.sub(r"&lt;\1untrusted_fleet_data", raw)
    return f'<untrusted_fleet_data source="resolution_note">\n{escaped}\n</untrusted_fleet_data>'


def _normalize_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_intelligence_finding_key(finding: Dict[str, Any]) -> Optional[str]:
    """Derive canonical finding_key matching MorningBriefingService BriefingItem.id."""
    finding_id = str(finding.get("finding_id") or "").strip()
    if not finding_id:
        return None

    raw_cat = str(finding.get("category") or "").strip().upper()
    domain = _CATEGORY_TO_DOMAIN.get(raw_cat, raw_cat.lower() or "fleet")
    raw_eid = finding.get("entity_id")

    if domain == "fuel":
        eid = str(raw_eid).strip() if raw_eid else "fleet"
    elif domain in ("maintenance", "trip"):
        eid = str(raw_eid).strip() if raw_eid else finding_id
    else:
        eid = str(raw_eid).strip() if raw_eid else "fleet"

    return f"{domain}:{eid}:{finding_id}"


async def fetch_resolutions_by_keys(
    session: AsyncSession,
    company_id: int,
    finding_keys: Iterable[str],
) -> Dict[str, FindingResolution]:
    """Single tenant-scoped batch query fetching FindingResolution rows for candidate keys."""
    keys = list({str(k).strip() for k in finding_keys if k})
    if not keys:
        return {}

    rows = (
        await session.execute(
            select(FindingResolution).where(
                FindingResolution.company_id == int(company_id),
                FindingResolution.finding_key.in_(keys),
            )
        )
    ).scalars().all()
    return {r.finding_key: r for r in rows}


def evaluate_resolution_state(
    res: FindingResolution,
    now: Optional[datetime] = None,
    *,
    wrap_for_llm: bool = False,
) -> Dict[str, Any]:
    """
    Evaluate whether a FindingResolution suppresses an active finding, leaves it
    acknowledged, or resurfaces it as follow-up due after snooze expiration.
    """
    ref_now = _normalize_utc(now or datetime.now(timezone.utc))
    snooze_dt = _normalize_utc(res.snooze_until)
    note_val = wrap_untrusted_note(res.reason_note) if wrap_for_llm else res.reason_note
    snooze_iso = snooze_dt.isoformat() if snooze_dt else None

    if res.status == "RESOLVED":
        return {
            "state": "suppressed",
            "follow_up_due": False,
            "resolution_context": {
                "finding_key": res.finding_key,
                "status": res.status,
                "reason_note": note_val,
                "snooze_until": snooze_iso,
            },
            "prior_resolution": None,
        }

    if res.status == "SNOOZED":
        if snooze_dt is not None and snooze_dt > ref_now:
            return {
                "state": "suppressed",
                "follow_up_due": False,
                "resolution_context": {
                    "finding_key": res.finding_key,
                    "status": res.status,
                    "reason_note": note_val,
                    "snooze_until": snooze_iso,
                },
                "prior_resolution": None,
            }

        reason_label = note_val or "no reason provided"
        return {
            "state": "follow_up_due",
            "follow_up_due": True,
            "resolution_context": None,
            "prior_resolution": {
                "status": res.status,
                "reason_note": note_val,
                "snoozed_until": snooze_iso,
                "notice": f"Snoozed earlier ('{reason_label}') — snooze expired and issue is still active.",
            },
        }

    # ACKNOWLEDGED
    return {
        "state": "acknowledged",
        "follow_up_due": False,
        "resolution_context": {
            "finding_key": res.finding_key,
            "status": res.status,
            "reason_note": note_val,
            "snooze_until": snooze_iso,
        },
        "prior_resolution": None,
    }


async def enrich_intelligence_payload_dict(
    session: AsyncSession,
    company_id: int,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Batch-enrich serialized FleetIntelligenceEngine payloads with Operational Memory
    (`resolution_context` / `follow_up_due` / `prior_resolution`) in one DB query.
    All manager-entered `reason_note` values are wrapped in `<untrusted_fleet_data>`.
    """
    if not isinstance(payload, dict):
        return payload

    candidate_items: List[tuple[Dict[str, Any], str]] = []
    for key in ("findings", "anomalies", "key_findings"):
        items = payload.get(key)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            fkey = compute_intelligence_finding_key(item)
            if fkey:
                item["finding_key"] = fkey
                candidate_items.append((item, fkey))

    if not candidate_items:
        return payload

    res_by_key = await fetch_resolutions_by_keys(
        session=session,
        company_id=company_id,
        finding_keys=[fk for _, fk in candidate_items],
    )
    if not res_by_key:
        return payload

    now = datetime.now(timezone.utc)
    for item, fkey in candidate_items:
        res = res_by_key.get(fkey)
        if not res:
            continue
        evaluated = evaluate_resolution_state(res, now=now, wrap_for_llm=True)
        if evaluated["resolution_context"] is not None:
            ctx = dict(evaluated["resolution_context"])
            if evaluated["state"] == "suppressed":
                ctx["guidance"] = (
                    "Manager already acknowledged/snoozed or resolved this issue; "
                    "briefly respect their note rather than nagging unless asked."
                )
            item["resolution_context"] = ctx
        if evaluated["follow_up_due"]:
            item["follow_up_due"] = True
            item["prior_resolution"] = evaluated["prior_resolution"]

    return payload
