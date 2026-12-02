"""
FleetGuard — Document Expiry Validation & Monitoring Engine

Provides:
1. Strict backend enforcement of mandatory expiry dates (with authorized non-expiring audit overrides)
2. Unified compliance status computation (VALID, EXPIRING_SOON, EXPIRED, NON_EXPIRING, PENDING_VERIFICATION, REJECTED)
3. Fleet-wide expiry summary & deduplicated multi-threshold alert sweeping
"""

from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from dateutil import parser as dateutil_parser
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.document import (
    Document,
    DocumentExpiryAlert,
    DocumentExpiryConfig,
    DocumentVerificationStatus,
)
from models.driver_domain import Driver
from models.notification import NotificationCategory
from models.permit_entity import PermitEntity
from models.user import UserRole
from models.vehicle_domain import Vehicle
from services.realtime_sync import emit_realtime_notification

AUTHORIZED_NON_EXPIRING_ROLES = {
    UserRole.COMPANY_ADMIN,
    UserRole.SUPER_ADMIN,
    UserRole.ADMIN,
}

DEFAULT_REMINDER_DAYS = [30, 15, 7, 1, 0]


def parse_date_safe(val: Optional[Any]) -> Optional[date]:
    """Safely parse YYYY-MM-DD / date / datetime / string into a date."""
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    raw = str(val).strip()
    if not raw or raw.lower() in ("none", "null", "n/a", "na", ""):
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        try:
            return dateutil_parser.parse(raw).date()
        except Exception:
            return None


def validate_expiry_or_raise(
    *,
    expiry_date: Optional[str],
    issue_date: Optional[str] = None,
    is_non_expiring: bool = False,
    non_expiring_justification: Optional[str] = None,
    user_role: Optional[UserRole] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """
    Validate mandatory document expiration date or authorized non-expiring override.
    Returns normalized `(expiry_date_iso, issue_date_iso)`.
    """
    norm_issue: Optional[str] = None
    parsed_issue: Optional[date] = None
    if issue_date and str(issue_date).strip():
        parsed_issue = parse_date_safe(issue_date)
        if not parsed_issue:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid issue_date '{issue_date}'. Use YYYY-MM-DD format.",
            )
        norm_issue = parsed_issue.isoformat()

    if is_non_expiring:
        if user_role is not None and user_role not in AUTHORIZED_NON_EXPIRING_ROLES:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only authorized company admins or compliance officers can mark a document as non-expiring.",
            )
        if not non_expiring_justification or len(non_expiring_justification.strip()) < 5:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Written justification (at least 5 characters) is mandatory when marking a document non-expiring.",
            )
        return None, norm_issue

    if not expiry_date or not str(expiry_date).strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Expiration date (expiry_date) is mandatory for all documents unless explicitly marked non-expiring by an authorized admin.",
        )

    parsed_exp = parse_date_safe(expiry_date)
    if not parsed_exp:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid expiry_date '{expiry_date}'. Use YYYY-MM-DD format.",
        )

    if parsed_issue and parsed_exp < parsed_issue:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="expiry_date cannot be earlier than issue_date.",
        )

    return parsed_exp.isoformat(), norm_issue


def compute_expiry_status(
    expiry_date_val: Optional[Any],
    *,
    is_non_expiring: bool = False,
    verification_status: Optional[Any] = None,
    warning_days: int = 30,
    today: Optional[date] = None,
) -> Tuple[Optional[int], str]:
    """
    Compute `(days_remaining, expiry_status)` accurately.
    Returns status from: EXPIRED, EXPIRING_SOON, VALID, NON_EXPIRING, REJECTED, PENDING_VERIFICATION.
    """
    ver_str = (
        verification_status.value
        if hasattr(verification_status, "value")
        else str(verification_status or "")
    ).upper()
    if ver_str == "REJECTED":
        parsed_exp = parse_date_safe(expiry_date_val)
        ref_today = today or date.today()
        days_rem = (parsed_exp - ref_today).days if parsed_exp else None
        return days_rem, "REJECTED"

    if is_non_expiring:
        return None, "NON_EXPIRING"

    parsed_exp = parse_date_safe(expiry_date_val)
    if not parsed_exp:
        if ver_str == "PENDING":
            return None, "PENDING_VERIFICATION"
        return None, "MISSING_EXPIRY"

    ref_today = today or date.today()
    days_rem = (parsed_exp - ref_today).days
    if days_rem < 0:
        return days_rem, "EXPIRED"
    if days_rem <= warning_days:
        return days_rem, "EXPIRING_SOON"
    if ver_str == "PENDING":
        return days_rem, "PENDING_VERIFICATION"
    return days_rem, "VALID"


def compute_entity_doc_compliance_status(url: Optional[str], expiry_date_val: Optional[Any], warning_days: int = 30) -> str:
    """Compute realistic vehicle/driver compliance badge without ever faking VALID."""
    if not url and not expiry_date_val:
        return "MISSING"
    if not expiry_date_val:
        return "UNVERIFIED"
    _, status_str = compute_expiry_status(expiry_date_val, warning_days=warning_days)
    return status_str


class DocumentExpiryService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_or_create_config(self, company_id: int) -> DocumentExpiryConfig:
        cfg = (
            await self.db.execute(
                select(DocumentExpiryConfig).where(DocumentExpiryConfig.company_id == company_id)
            )
        ).scalar_one_or_none()
        if not cfg:
            cfg = DocumentExpiryConfig(
                company_id=company_id,
                reminder_days=list(DEFAULT_REMINDER_DAYS),
                auto_notify_driver=True,
                auto_notify_owner=True,
            )
            self.db.add(cfg)
            await self.db.flush()
        return cfg

    async def update_config(
        self,
        *,
        company_id: int,
        reminder_days: List[int],
        auto_notify_driver: bool,
        auto_notify_owner: bool,
        actor: str,
    ) -> DocumentExpiryConfig:
        cfg = await self.get_or_create_config(company_id)
        cleaned_days = sorted({int(d) for d in reminder_days if int(d) >= 0}, reverse=True)
        cfg.reminder_days = cleaned_days or list(DEFAULT_REMINDER_DAYS)
        cfg.auto_notify_driver = auto_notify_driver
        cfg.auto_notify_owner = auto_notify_owner
        cfg.updated_by = actor
        self.db.add(cfg)
        await self.db.commit()
        await self.db.refresh(cfg)
        return cfg

    async def collect_company_tracked_documents(self, company_id: int) -> List[Dict[str, Any]]:
        """Gather authoritative Document records plus Vehicle/Driver/PermitEntity dates (deduplicated)."""
        cfg = await self.get_or_create_config(company_id)
        warn_days = max(cfg.reminder_days) if cfg.reminder_days else 30
        today = date.today()
        items: List[Dict[str, Any]] = []
        seen_keys = set()

        docs = list(
            (await self.db.execute(select(Document).where(Document.company_id == company_id))).scalars().all()
        )
        for d in docs:
            days_rem, exp_status = compute_expiry_status(
                d.expiry_date,
                is_non_expiring=d.is_non_expiring,
                verification_status=d.verification_status,
                warning_days=warn_days,
                today=today,
            )
            key = (str(d.target_type or "").upper(), str(d.target_id or ""), str(d.category or "").upper())
            if d.target_type and d.target_id and d.category:
                seen_keys.add(key)
            items.append({
                "document_id": str(d.id),
                "name": d.name or d.original_filename,
                "category": d.category or "OTHER",
                "target_type": (d.target_type or "COMPANY").upper(),
                "target_id": str(d.target_id or ""),
                "expiry_date": d.expiry_date,
                "is_non_expiring": d.is_non_expiring,
                "verification_status": d.verification_status.value if hasattr(d.verification_status, "value") else str(d.verification_status),
                "expiry_status": exp_status,
                "days_remaining": days_rem,
                "driver_id": int(d.target_id) if (d.target_type or "").upper() == "DRIVER" and str(d.target_id or "").isdigit() else None,
            })

        # Vehicle column fallbacks
        vehicles = list((await self.db.execute(select(Vehicle).where(Vehicle.company_id == company_id))).scalars().all())
        for v in vehicles:
            for attr, cat, exp_attr in (
                ("insurance_url", "INSURANCE", "insurance_expiry"),
                ("puc_url", "PUC", "puc_expiry"),
                ("fitness_url", "FITNESS", "fitness_expiry"),
                ("permit_url", "NATIONAL_PERMIT", "permit_expiry"),
            ):
                exp_val = getattr(v, exp_attr, None)
                url_val = getattr(v, attr, None)
                if not exp_val and not url_val:
                    continue
                key = ("VEHICLE", str(v.id), cat)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                days_rem, exp_status = compute_expiry_status(exp_val, warning_days=warn_days, today=today)
                items.append({
                    "document_id": f"veh_{v.id}_{cat.lower()}",
                    "name": f"{v.registration_number} - {cat.replace('_', ' ').title()}",
                    "category": cat,
                    "target_type": "VEHICLE",
                    "target_id": str(v.id),
                    "expiry_date": exp_val.isoformat() if exp_val else None,
                    "is_non_expiring": False,
                    "verification_status": "APPROVED",
                    "expiry_status": exp_status,
                    "days_remaining": days_rem,
                    "driver_id": v.assigned_driver_id,
                })

        # Driver license expiry fallback
        drivers = list((await self.db.execute(select(Driver).where(Driver.company_id == company_id))).scalars().all())
        for drv in drivers:
            if not drv.license_valid_until:
                continue
            key = ("DRIVER", str(drv.id), "DRIVING_LICENSE")
            if key in seen_keys or ("DRIVER", str(drv.id), "DRIVING LICENSE") in seen_keys:
                continue
            days_rem, exp_status = compute_expiry_status(drv.license_valid_until, warning_days=warn_days, today=today)
            items.append({
                "document_id": f"drv_{drv.id}_license",
                "name": f"{drv.name} - Driving License",
                "category": "DRIVING_LICENSE",
                "target_type": "DRIVER",
                "target_id": str(drv.id),
                "expiry_date": drv.license_valid_until.isoformat(),
                "is_non_expiring": False,
                "verification_status": "APPROVED",
                "expiry_status": exp_status,
                "days_remaining": days_rem,
                "driver_id": drv.id,
            })

        # Permit Entity fallback
        permits = list((await self.db.execute(select(PermitEntity).where(PermitEntity.company_id == company_id))).scalars().all())
        for pe in permits:
            if not pe.expiry_date:
                continue
            days_rem, exp_status = compute_expiry_status(pe.expiry_date, warning_days=warn_days, today=today)
            items.append({
                "document_id": f"permit_{pe.id}",
                "name": f"{pe.name} - Entity Permit",
                "category": "COMPANY_PERMIT",
                "target_type": "PERMIT_ENTITY",
                "target_id": str(pe.id),
                "expiry_date": pe.expiry_date,
                "is_non_expiring": False,
                "verification_status": "APPROVED",
                "expiry_status": exp_status,
                "days_remaining": days_rem,
                "driver_id": None,
            })

        return items

    async def get_expiry_summary(self, company_id: int) -> Dict[str, Any]:
        cfg = await self.get_or_create_config(company_id)
        items = await self.collect_company_tracked_documents(company_id)
        counts = {
            "total": len(items),
            "valid": 0,
            "expiring_soon": 0,
            "expired": 0,
            "non_expiring": 0,
            "pending_verification": 0,
            "rejected": 0,
            "missing_expiry": 0,
        }
        urgent: List[Dict[str, Any]] = []
        for it in items:
            st = it["expiry_status"]
            if st == "VALID":
                counts["valid"] += 1
            elif st == "EXPIRING_SOON":
                counts["expiring_soon"] += 1
                urgent.append(it)
            elif st == "EXPIRED":
                counts["expired"] += 1
                urgent.append(it)
            elif st == "NON_EXPIRING":
                counts["non_expiring"] += 1
            elif st == "PENDING_VERIFICATION":
                counts["pending_verification"] += 1
                if it["days_remaining"] is not None and it["days_remaining"] <= max(cfg.reminder_days or [30]):
                    urgent.append(it)
            elif st == "REJECTED":
                counts["rejected"] += 1
            elif st == "MISSING_EXPIRY":
                counts["missing_expiry"] += 1

        urgent.sort(key=lambda x: x["days_remaining"] if x["days_remaining"] is not None else 9999)
        return {
            **counts,
            "reminder_days": cfg.reminder_days or list(DEFAULT_REMINDER_DAYS),
            "urgent_items": urgent[:25],
        }

    async def sweep_expiry_alerts(self, company_id: Optional[int] = None) -> Dict[str, int]:
        """Evaluate expiring & expired documents and dispatch deduplicated notifications."""
        if company_id is not None:
            company_ids = [company_id]
        else:
            res = await self.db.execute(select(Document.company_id).where(Document.company_id.isnot(None)).distinct())
            company_ids = list({r[0] for r in res.all() if r[0]})
            # Include companies with vehicles
            vres = await self.db.execute(select(Vehicle.company_id).distinct())
            company_ids = sorted(set(company_ids) | {r[0] for r in vres.all() if r[0]})

        stats = {"companies_checked": len(company_ids), "alerts_sent": 0}
        for cid in company_ids:
            cfg = await self.get_or_create_config(cid)
            thresholds = sorted({int(d) for d in (cfg.reminder_days or DEFAULT_REMINDER_DAYS) if int(d) >= 0})
            items = await self.collect_company_tracked_documents(cid)
            for it in items:
                if it["is_non_expiring"] or it["days_remaining"] is None or not it["expiry_date"]:
                    continue
                days_rem = int(it["days_remaining"])
                matched_threshold: Optional[int] = None
                if days_rem < 0:
                    matched_threshold = -1
                else:
                    for th in thresholds:
                        if days_rem <= th:
                            matched_threshold = th
                            break
                if matched_threshold is None:
                    continue

                dup = (
                    await self.db.execute(
                        select(DocumentExpiryAlert).where(
                            DocumentExpiryAlert.company_id == cid,
                            DocumentExpiryAlert.document_id == it["document_id"],
                            DocumentExpiryAlert.expiry_date == it["expiry_date"],
                            DocumentExpiryAlert.threshold_days == matched_threshold,
                        )
                    )
                ).scalar_one_or_none()
                if dup:
                    continue

                alert_status = "EXPIRED" if days_rem < 0 else "EXPIRING_SOON"
                self.db.add(
                    DocumentExpiryAlert(
                        company_id=cid,
                        document_id=it["document_id"],
                        target_type=it["target_type"],
                        target_id=it["target_id"],
                        category=it["category"],
                        expiry_date=it["expiry_date"],
                        threshold_days=matched_threshold,
                        status=alert_status,
                    )
                )
                title = (
                    f"Document Expired: {it['name']}"
                    if days_rem < 0
                    else (
                        f"Document Expires Today: {it['name']}"
                        if days_rem == 0
                        else f"Document Expiring in {days_rem} Days: {it['name']}"
                    )
                )
                desc = f"{it['category']} expired on {it['expiry_date']}" if days_rem < 0 else f"{it['category']} expires on {it['expiry_date']}."
                target_drv = it["driver_id"] if cfg.auto_notify_driver else None
                if cfg.auto_notify_owner or target_drv:
                    await emit_realtime_notification(
                        self.db,
                        company_id=cid,
                        category=NotificationCategory.ALERT,
                        title=title,
                        description=desc,
                        event_type="document_expiry_alert",
                        payload={
                            "document_id": it["document_id"],
                            "expiry_date": it["expiry_date"],
                            "days_remaining": days_rem,
                            "status": alert_status,
                        },
                        target_driver_id=target_drv,
                        reference_type="document",
                        reference_id=it["document_id"],
                        action_url="/dashboard/documents",
                        persist_notification=cfg.auto_notify_owner,
                    )
                stats["alerts_sent"] += 1

        await self.db.commit()
        return stats
