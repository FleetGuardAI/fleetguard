"""
FleetGuard — Automated Vehicle Compliance Expiry Alert Service

Deliberately isolated from `DocumentRepository` to avoid circular imports.
Evaluates `insurance_expiry`, `fitness_expiry`, `puc_expiry`, and `permit_expiry`
for active vehicles against IST (`Asia/Kolkata`) date, deduplicates alerts by
`(org_id, vehicle_id, doc_type, expiry_date)`, escalates severity bands in place,
and supports one-tap renewal + snooze workflows.
"""

from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database import bind_session_tenant
from models.compliance_alert import ComplianceAlert
from models.vehicle_domain import Vehicle, VehicleStatus

try:
    from zoneinfo import ZoneInfo

    _IST_TZ = ZoneInfo("Asia/Kolkata")
except Exception:  # pragma: no cover - fallback when tzdata is absent
    _IST_TZ = timezone(timedelta(hours=5, minutes=30))

logger = logging.getLogger("fleetguard.compliance_alerts")

COMPLIANCE_DOC_FIELDS: Tuple[Tuple[str, str, str, str], ...] = (
    ("INSURANCE", "insurance_expiry", "insurance_url", "Insurance"),
    ("FITNESS", "fitness_expiry", "fitness_url", "Fitness"),
    ("PUC", "puc_expiry", "puc_url", "PUC"),
    ("PERMIT", "permit_expiry", "permit_url", "Permit"),
)

COMPLIANCE_DOC_MAP: Dict[str, Tuple[str, str, str]] = {
    doc_type: (expiry_col, url_col, label)
    for doc_type, expiry_col, url_col, label in COMPLIANCE_DOC_FIELDS
}

_SEVERITY_RANK: Dict[str, int] = {
    "MEDIUM": 1,
    "HIGH": 2,
    "CRITICAL": 3,
}

_WINDOW_DAYS = 15
_last_daily_scan_ist_date: Optional[date] = None


def ist_today() -> date:
    """Return current calendar date in IST (`Asia/Kolkata`)."""
    return datetime.now(_IST_TZ).date()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_date(val: Any) -> Optional[date]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    return None


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def normalize_doc_type(raw: str) -> str:
    val = (raw or "").strip().upper()
    if val not in COMPLIANCE_DOC_MAP:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="doc_type must be one of INSURANCE, FITNESS, PUC, PERMIT.",
        )
    return val


def classify_compliance_expiry(
    expiry_date: date,
    reference_today_ist: date,
) -> Tuple[Optional[str], Optional[str], int]:
    """
    Classify expiry into `(status, severity, days_remaining)`:
      - `days_remaining < 0`: `('EXPIRED', 'CRITICAL', days_remaining)`
      - `0 <= days_remaining <= 3`: `('URGENT', 'HIGH', days_remaining)`
      - `4 <= days_remaining <= 15`: `('EXPIRING_SOON', 'MEDIUM', days_remaining)`
      - `days_remaining > 15`: `(None, None, days_remaining)`
    """
    days_remaining = (expiry_date - reference_today_ist).days
    if days_remaining < 0:
        return "EXPIRED", "CRITICAL", days_remaining
    if days_remaining <= 3:
        return "URGENT", "HIGH", days_remaining
    if days_remaining <= _WINDOW_DAYS:
        return "EXPIRING_SOON", "MEDIUM", days_remaining
    return None, None, days_remaining


def build_compliance_message(
    registration_number: str,
    doc_label: str,
    expiry_date: date,
    alert_status: str,
    days_remaining: int,
) -> str:
    reg = (registration_number or "Vehicle").strip()
    iso = expiry_date.isoformat()
    if days_remaining < 0 or alert_status == "EXPIRED":
        abs_d = abs(days_remaining)
        day_word = "day" if abs_d == 1 else "days"
        return f"{doc_label} for {reg} expired {abs_d} {day_word} ago ({iso}). Renew immediately."
    if days_remaining == 0:
        return f"{doc_label} for {reg} expires today ({iso}). Renew immediately."
    day_word = "day" if days_remaining == 1 else "days"
    return f"{doc_label} for {reg} expires in {days_remaining} {day_word} ({iso})."


def parse_compliance_alert_uuid(raw_id: str) -> uuid.UUID:
    cleaned = str(raw_id or "").strip()
    if cleaned.startswith("compliance:"):
        cleaned = cleaned.split(":", 1)[1]
    try:
        return uuid.UUID(cleaned)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Compliance alert not found.",
        )


def build_urgent_compliance_hinglish_mention(alerts: Iterable[Any]) -> Optional[str]:
    """
    Build a brief Hinglish mention whenever an org has 1+ urgent (`<= 3` days)
    or expired compliance alerts.
    """
    urgent_vehicle_ids: set[int] = set()
    urgent_doc_labels: List[str] = []
    has_expired = False
    fallback_count = 0

    for item in alerts:
        status_val = str(getattr(item, "status", "") or "").upper()
        days_val = getattr(item, "days_remaining", None)
        doc_raw = str(getattr(item, "doc_type", "") or "").upper()
        vid = getattr(item, "vehicle_id", None)
        if status_val == "RESOLVED":
            continue
        is_urgent = status_val in ("EXPIRED", "URGENT") or (
            days_val is not None and int(days_val) <= 3
        )
        if not is_urgent:
            continue
        if status_val == "EXPIRED" or (days_val is not None and int(days_val) < 0):
            has_expired = True
        if vid is not None:
            urgent_vehicle_ids.add(int(vid))
        else:
            fallback_count += 1
        label = COMPLIANCE_DOC_MAP.get(doc_raw, (None, None, "Document"))[2]
        if label not in urgent_doc_labels:
            urgent_doc_labels.append(label)

    count = len(urgent_vehicle_ids) if urgent_vehicle_ids else fallback_count
    if count <= 0:
        return None

    docs_str = "/".join(urgent_doc_labels[:2]) if urgent_doc_labels else "Document"
    if count == 1:
        if has_expired:
            return f"1 gaadi ka {docs_str} expire ho chuka hai."
        return f"1 gaadi ka {docs_str} expire hone wala hai."
    if has_expired:
        return f"{count} gaadiyon ke {docs_str} expire ho chuke hain."
    return f"{count} gaadiyon ke {docs_str} expire hone wale hain."


async def _dispatch_whatsapp_notifications(
    db: AsyncSession,
    org_id: int,
    alerts_to_notify: List[Tuple[ComplianceAlert, str]],
) -> None:
    if not alerts_to_notify:
        return
    try:
        from config import settings

        if not settings.WHATSAPP_ENABLED:
            return
        from services.whatsapp_service import WhatsAppService

        wa = WhatsAppService()
        now_utc = _utcnow()
        for alert, text in alerts_to_notify:
            wamid = await wa.send_compliance_expiry_alert(
                db=db,
                company_id=org_id,
                alert_id=str(alert.id),
                message_text=text,
            )
            if wamid is not None or settings.WHATSAPP_ENABLED:
                alert.last_notified_severity = alert.severity
                alert.last_notified_at = now_utc
        await db.flush()
    except Exception as exc:
        logger.warning("Compliance WhatsApp alert dispatch failed cleanly: %s", exc)


async def _scan_org_vehicles(
    db: AsyncSession,
    *,
    org_id: int,
    vehicle_id: Optional[int],
    ref_today: date,
    notify_whatsapp: bool,
) -> Dict[str, int]:
    await bind_session_tenant(db, org_id)

    veh_stmt = select(Vehicle).where(Vehicle.company_id == org_id)
    if vehicle_id is not None:
        veh_stmt = veh_stmt.where(Vehicle.id == vehicle_id)
    else:
        veh_stmt = veh_stmt.where(Vehicle.status == VehicleStatus.ACTIVE)

    vehicles = list((await db.execute(veh_stmt)).scalars().all())
    if not vehicles:
        return {
            "scanned_vehicles": 0,
            "created": 0,
            "escalated": 0,
            "updated": 0,
            "resolved": 0,
        }

    veh_ids = [v.id for v in vehicles]
    existing_rows = list(
        (
            await db.execute(
                select(ComplianceAlert).where(
                    ComplianceAlert.org_id == org_id,
                    ComplianceAlert.vehicle_id.in_(veh_ids),
                )
            )
        )
        .scalars()
        .all()
    )

    by_veh_doc: Dict[Tuple[int, str], List[ComplianceAlert]] = {}
    by_exact_key: Dict[Tuple[int, str, date], ComplianceAlert] = {}
    for row in existing_rows:
        by_veh_doc.setdefault((row.vehicle_id, row.doc_type), []).append(row)
        by_exact_key[(row.vehicle_id, row.doc_type, row.expiry_date)] = row

    now_utc = _utcnow()
    created = 0
    escalated = 0
    updated = 0
    resolved = 0
    notify_queue: List[Tuple[ComplianceAlert, str]] = []

    for veh in vehicles:
        is_active = veh.status == VehicleStatus.ACTIVE
        for doc_type, exp_col, _, doc_label in COMPLIANCE_DOC_FIELDS:
            current_exp = _as_date(getattr(veh, exp_col, None))

            # Auto-resolve any open alerts for this (vehicle, doc_type) that no longer apply
            for existing in by_veh_doc.get((veh.id, doc_type), []):
                if existing.status == "RESOLVED":
                    continue
                needs_resolve = (
                    not is_active
                    or current_exp is None
                    or existing.expiry_date != current_exp
                    or (current_exp - ref_today).days > _WINDOW_DAYS
                )
                if needs_resolve:
                    existing.status = "RESOLVED"
                    existing.resolved_at = now_utc
                    existing.updated_at = now_utc
                    resolved += 1

            if not is_active or current_exp is None:
                continue

            new_status, new_severity, days_remaining = classify_compliance_expiry(
                current_exp,
                ref_today,
            )
            if new_status is None or new_severity is None:
                continue

            msg = build_compliance_message(
                veh.registration_number,
                doc_label,
                current_exp,
                new_status,
                days_remaining,
            )
            existing_exact = by_exact_key.get((veh.id, doc_type, current_exp))

            if existing_exact is None:
                alert = ComplianceAlert(
                    id=uuid.uuid4(),
                    org_id=org_id,
                    vehicle_id=veh.id,
                    doc_type=doc_type,
                    expiry_date=current_exp,
                    status=new_status,
                    severity=new_severity,
                    days_remaining=days_remaining,
                    message=msg,
                    created_at=now_utc,
                    updated_at=now_utc,
                )
                db.add(alert)
                by_exact_key[(veh.id, doc_type, current_exp)] = alert
                by_veh_doc.setdefault((veh.id, doc_type), []).append(alert)
                created += 1
                notify_queue.append(
                    (alert, f"Compliance Alert ({veh.registration_number}): {msg}")
                )
                continue

            if existing_exact.status == "RESOLVED":
                # Keep resolved rows closed unless the expiry_date itself changed
                continue

            prev_rank = _SEVERITY_RANK.get(existing_exact.severity, 0)
            new_rank = _SEVERITY_RANK.get(new_severity, 0)

            if new_rank > prev_rank:
                existing_exact.severity = new_severity
                existing_exact.status = new_status
                existing_exact.days_remaining = days_remaining
                existing_exact.message = msg
                existing_exact.updated_at = now_utc
                if new_status == "EXPIRED":
                    # Expired documents always resurface even if previously snoozed
                    existing_exact.snoozed_until = None
                escalated += 1
                if (
                    new_severity == "CRITICAL"
                    and existing_exact.last_notified_severity != "CRITICAL"
                ):
                    notify_queue.append(
                        (
                            existing_exact,
                            f"URGENT Compliance Expired ({veh.registration_number}): {msg}",
                        )
                    )
            elif (
                existing_exact.days_remaining != days_remaining
                or existing_exact.status != new_status
                or existing_exact.message != msg
            ):
                existing_exact.days_remaining = days_remaining
                existing_exact.status = new_status
                existing_exact.message = msg
                existing_exact.updated_at = now_utc
                updated += 1

    await db.flush()
    if notify_whatsapp and notify_queue:
        await _dispatch_whatsapp_notifications(db, org_id, notify_queue)

    return {
        "scanned_vehicles": len(vehicles),
        "created": created,
        "escalated": escalated,
        "updated": updated,
        "resolved": resolved,
    }


async def scan_vehicle_compliance(
    db: AsyncSession,
    org_id: Optional[int] = None,
    vehicle_id: Optional[int] = None,
    *,
    today_ist: Optional[date] = None,
    notify_whatsapp: bool = True,
) -> Dict[str, int]:
    """
    Scan vehicle compliance expiries (`insurance_expiry`, `fitness_expiry`,
    `puc_expiry`, `permit_expiry`) against today's IST (`Asia/Kolkata`) date.
    Deduplicates on `(org_id, vehicle_id, doc_type, expiry_date)`.
    """
    ref_today = today_ist or ist_today()
    totals = {
        "scanned_vehicles": 0,
        "created": 0,
        "escalated": 0,
        "updated": 0,
        "resolved": 0,
    }

    if org_id is not None:
        return await _scan_org_vehicles(
            db,
            org_id=int(org_id),
            vehicle_id=vehicle_id,
            ref_today=ref_today,
            notify_whatsapp=notify_whatsapp,
        )

    if vehicle_id is not None:
        veh = await db.get(Vehicle, vehicle_id)
        if veh is None:
            return totals
        return await _scan_org_vehicles(
            db,
            org_id=int(veh.company_id),
            vehicle_id=veh.id,
            ref_today=ref_today,
            notify_whatsapp=notify_whatsapp,
        )

    # Multi-tenant daily sweep: iterate per org with PostgreSQL RLS tenant binding
    org_ids = list(
        (
            await db.execute(
                select(Vehicle.company_id)
                .where(Vehicle.status == VehicleStatus.ACTIVE)
                .distinct()
            )
        )
        .scalars()
        .all()
    )
    for cid in org_ids:
        if cid is None:
            continue
        sub = await _scan_org_vehicles(
            db,
            org_id=int(cid),
            vehicle_id=None,
            ref_today=ref_today,
            notify_whatsapp=notify_whatsapp,
        )
        for k, v in sub.items():
            totals[k] = totals.get(k, 0) + v
        await db.commit()

    return totals


async def run_daily_vehicle_compliance_scan_if_due(
    db: AsyncSession,
    *,
    force: bool = False,
) -> Optional[Dict[str, int]]:
    """
    Idempotent daily IST entrypoint invoked by the background sweeper loop so
    compliance expiry alerts refresh once per IST calendar day.
    """
    global _last_daily_scan_ist_date
    today = ist_today()
    if not force and _last_daily_scan_ist_date == today:
        return None
    summary = await scan_vehicle_compliance(db, today_ist=today)
    _last_daily_scan_ist_date = today
    return summary


class ComplianceAlertService:
    """Service class orchestrating vehicle compliance alerts, renewals, and snoozes."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def scan_vehicle_compliance(
        self,
        org_id: Optional[int] = None,
        vehicle_id: Optional[int] = None,
        *,
        today_ist: Optional[date] = None,
        notify_whatsapp: bool = True,
    ) -> Dict[str, int]:
        return await scan_vehicle_compliance(
            self.db,
            org_id=org_id,
            vehicle_id=vehicle_id,
            today_ist=today_ist,
            notify_whatsapp=notify_whatsapp,
        )

    async def renew_vehicle_compliance(
        self,
        *,
        vehicle_id: int,
        org_id: int,
        user_id: int,
        doc_type: str,
        new_expiry_date: date,
        staged_upload_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        await bind_session_tenant(self.db, org_id)
        norm_doc_type = normalize_doc_type(doc_type)
        expiry_col, url_col, doc_label = COMPLIANCE_DOC_MAP[norm_doc_type]

        vehicle = (
            await self.db.execute(
                select(Vehicle).where(
                    Vehicle.id == vehicle_id,
                    Vehicle.company_id == org_id,
                )
            )
        ).scalar_one_or_none()
        if vehicle is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Vehicle not found.",
            )

        setattr(vehicle, expiry_col, new_expiry_date)

        promoted_doc_id: Optional[str] = None
        document_path: Optional[str] = getattr(vehicle, url_col, None)
        if staged_upload_id and str(staged_upload_id).strip():
            from services.document_link_service import promote_staged_upload

            doc_row = await promote_staged_upload(
                self.db,
                org_id=org_id,
                upload_id=str(staged_upload_id).strip(),
                entity_type="VEHICLE",
                entity_id=vehicle.id,
                doc_type=norm_doc_type,
                uploaded_by=f"user_{user_id}",
                expiry_date=new_expiry_date.isoformat(),
                document_number=vehicle.registration_number,
            )
            promoted_doc_id = str(doc_row.id)
            document_path = doc_row.storage_path
            setattr(vehicle, url_col, document_path)

        # Resolve any open compliance alerts for this (vehicle_id, doc_type)
        now_utc = _utcnow()
        open_alerts = list(
            (
                await self.db.execute(
                    select(ComplianceAlert).where(
                        ComplianceAlert.org_id == org_id,
                        ComplianceAlert.vehicle_id == vehicle.id,
                        ComplianceAlert.doc_type == norm_doc_type,
                        ComplianceAlert.status != "RESOLVED",
                    )
                )
            )
            .scalars()
            .all()
        )
        resolved_ids: List[str] = []
        for alert in open_alerts:
            alert.status = "RESOLVED"
            alert.resolved_at = now_utc
            alert.resolved_by_user_id = user_id
            alert.updated_at = now_utc
            resolved_ids.append(str(alert.id))

        await self.db.commit()
        await self.db.refresh(vehicle)

        return {
            "status": "ok",
            "vehicle_id": vehicle.id,
            "registration_number": vehicle.registration_number,
            "doc_type": norm_doc_type,
            "doc_label": doc_label,
            "new_expiry_date": new_expiry_date.isoformat(),
            "document_id": promoted_doc_id,
            "document_path": document_path,
            "resolved_alert_ids": resolved_ids,
        }

    async def snooze_compliance_alert(
        self,
        *,
        alert_id: str,
        org_id: int,
        days: int = 3,
    ) -> Dict[str, Any]:
        await bind_session_tenant(self.db, org_id)
        alert_uuid = parse_compliance_alert_uuid(alert_id)
        alert = (
            await self.db.execute(
                select(ComplianceAlert).where(
                    ComplianceAlert.id == alert_uuid,
                    ComplianceAlert.org_id == org_id,
                )
            )
        ).scalar_one_or_none()
        if alert is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Compliance alert not found.",
            )

        now_utc = _utcnow()
        snooze_until = now_utc + timedelta(days=max(1, min(int(days or 3), 30)))
        alert.snoozed_until = snooze_until
        alert.updated_at = now_utc
        await self.db.commit()

        return {
            "status": "ok",
            "id": str(alert.id),
            "snoozed_until": snooze_until.isoformat(),
        }
