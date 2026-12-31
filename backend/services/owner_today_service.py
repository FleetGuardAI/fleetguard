"""
FleetGuard — Owner Today Action Feed Service

Aggregates caught cash leaks, pending approval/exception action cards, active
trips, and morning briefing metadata for a single authenticated tenant.
Strictly enforces company_id scoping and PostgreSQL RLS session binding.
"""

from __future__ import annotations

import enum
import logging
import os
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import HTTPException, status
from sqlalchemy import String, and_, cast, desc, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, noload, selectinload

from config import settings
from database import bind_session_tenant
from models.approval_queue import CopilotApprovalQueueItem
from models.compliance_alert import ComplianceAlert
from models.derived_fuel_metrics import EntityTypeEnum
from models.document import Document
from models.driver_domain import Driver
from models.driver_wallet import TransactionStatus, WalletTransaction
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from models.fuel_financial_impact import FinancialImpact
from models.location_tracking import AlertType, LocationAlert, VehicleCurrentLocation, VehicleLocation
from models.operational_event import (
    CaptureMethod,
    EntityType,
    EventType,
    VerificationStatus as OESVerificationStatus,
)
from models.operational_memory import FindingResolution
from models.payment_domain import (
    DriverAdvance,
    PaymentLifecycleStatus,
    PaymentTransaction,
    PaymentTransactionType,
)
from models.proof_of_delivery import ProofOfDelivery
from models.trip_domain import Trip, TripStatus
from models.ulip import FastagTollTransaction
from models.vehicle_domain import Vehicle, VehicleStatus
from repositories.operational_event_repository import OperationalEventRepository
from routers.location_tracking import classify_ping_freshness
from schemas.owner_today import (
    ActiveTripPreview,
    ApprovalResolveDecision,
    ApprovalResolveResponse,
    TodayActionCard,
    TodayCardType,
    TodayFeedResponse,
    TodaySummary,
    TripStatusPill,
)
from services.approval_queue_service import ApprovalQueueService
from services.cache_service import cache_service
from services.compliance_alert_service import (
    COMPLIANCE_DOC_MAP,
    build_urgent_compliance_hinglish_mention,
)
from services.file_upload_service import storage_service
from services.gps_dropout_service import (
    GpsDropoutEvaluation,
    evaluate_company_gps_dropouts,
)
from services.operational_memory_service import evaluate_resolution_state, fetch_resolutions_by_keys

logger = logging.getLogger("fleetguard.services.owner_today")

_SILENT_GPS_HOURS = 24.0
_TODAY_FEED_CACHE_TTL_SECONDS = 30
_TODAY_FEED_MEM_LOCK = threading.Lock()
_TODAY_FEED_MEM_CACHE: Dict[int, Tuple[Dict[str, Any], float]] = {}


def _today_feed_cache_enabled() -> bool:
    if os.environ.get("ENABLE_TODAY_FEED_CACHE_IN_TESTS") == "1":
        return True
    if "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    return True


async def invalidate_today_feed_cache(company_id: Optional[int]) -> None:
    """Clear both process-local and Redis caches for `today-feed` on state mutations."""
    if not company_id:
        return
    cid = int(company_id)
    with _TODAY_FEED_MEM_LOCK:
        _TODAY_FEED_MEM_CACHE.pop(cid, None)
    try:
        await cache_service.invalidate(f"today_feed:{cid}")
    except Exception:
        pass


async def _get_cached_today_feed(company_id: int) -> Optional[TodayFeedResponse]:
    if not _today_feed_cache_enabled():
        return None
    cid = int(company_id)
    now_mono = time.monotonic()
    with _TODAY_FEED_MEM_LOCK:
        entry = _TODAY_FEED_MEM_CACHE.get(cid)
        if entry:
            payload_dict, expires_at = entry
            if now_mono < expires_at:
                return TodayFeedResponse.model_validate(payload_dict)
            _TODAY_FEED_MEM_CACHE.pop(cid, None)

    try:
        redis_payload = await cache_service.get(f"today_feed:{cid}")
        if isinstance(redis_payload, dict):
            with _TODAY_FEED_MEM_LOCK:
                _TODAY_FEED_MEM_CACHE[cid] = (
                    redis_payload,
                    now_mono + _TODAY_FEED_CACHE_TTL_SECONDS,
                )
            return TodayFeedResponse.model_validate(redis_payload)
    except Exception:
        pass
    return None


async def _set_cached_today_feed(company_id: int, resp: TodayFeedResponse) -> None:
    if not _today_feed_cache_enabled():
        return
    cid = int(company_id)
    payload_dict = resp.model_dump(mode="json")
    now_mono = time.monotonic()
    with _TODAY_FEED_MEM_LOCK:
        if len(_TODAY_FEED_MEM_CACHE) > 500:
            expired = [k for k, (_, exp) in _TODAY_FEED_MEM_CACHE.items() if exp <= now_mono]
            for k in expired:
                _TODAY_FEED_MEM_CACHE.pop(k, None)
        _TODAY_FEED_MEM_CACHE[cid] = (
            payload_dict,
            now_mono + _TODAY_FEED_CACHE_TTL_SECONDS,
        )
    try:
        await cache_service.set(
            f"today_feed:{cid}",
            payload_dict,
            ttl=_TODAY_FEED_CACHE_TTL_SECONDS,
        )
    except Exception:
        pass

_ACTIVE_TRIP_STATUSES = (
    TripStatus.IN_PROGRESS,
    TripStatus.DELAYED,
    TripStatus.PAUSED,
    TripStatus.ON_HOLD,
)


def _to_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _safe_int_rupees(raw: Any) -> int:
    if raw is None:
        return 0
    try:
        val = float(raw)
        if val != val:  # NaN check
            return 0
        return max(0, int(round(val)))
    except (TypeError, ValueError):
        return 0


def _unwrap_session(db_or_uow: Any) -> AsyncSession:
    session = getattr(db_or_uow, "session", None) or getattr(db_or_uow, "_session", None)
    return session if session is not None else db_or_uow


class ApprovalResolutionOutcome(str, enum.Enum):
    RESOLVED = "RESOLVED"
    ALREADY_RESOLVED = "ALREADY_RESOLVED"
    NOT_FOUND = "NOT_FOUND"


@dataclass(frozen=True)
class ApprovalResolutionResult:
    outcome: ApprovalResolutionOutcome
    approval_id: str
    decision: ApprovalResolveDecision
    resolved_via: str
    item_summary: Optional[str] = None
    existing_status: Optional[str] = None
    should_send_settlement_slip: bool = False
    trip_id: Optional[int] = None


async def _build_queue_item_summary(
    session: AsyncSession,
    company_id: int,
    row: CopilotApprovalQueueItem,
) -> str:
    payload = row.draft_payload or {}
    veh_reg: Optional[str] = None
    if row.vehicle_id is not None:
        veh_reg = (
            await session.execute(
                select(Vehicle.registration_number).where(
                    Vehicle.id == row.vehicle_id,
                    Vehicle.company_id == company_id,
                )
            )
        ).scalar_one_or_none()
    if not veh_reg and payload.get("vehicle_reg_raw"):
        veh_reg = str(payload["vehicle_reg_raw"])

    rupee_impact = _safe_int_rupees(
        row.rupee_impact_inr
        if row.rupee_impact_inr and row.rupee_impact_inr > 0
        else (
            payload.get("rupee_impact_inr")
            or payload.get("rupee_impact")
            or payload.get("amount_inr")
            or payload.get("estimated_financial_exposure")
            or payload.get("net_payable")
            or payload.get("amount")
        )
    )
    parts: List[str] = []
    if veh_reg:
        parts.append(veh_reg)
    if row.submission_type == "FUEL_RECEIPT":
        parts.append("bill")
    elif row.submission_type == "POD_UPLOAD":
        parts.append("POD")
    if rupee_impact > 0:
        parts.append(f"₹{rupee_impact:,}")
    return " ".join(parts) if parts else f"item {str(row.id)[:8]}"


async def resolve_approval_item(
    db: Any,
    tenant_id: int,
    approval_id: str,
    decision: ApprovalResolveDecision,
    resolved_via: Literal["owner_app", "whatsapp"] = "owner_app",
    reviewer_user_id: Optional[int] = None,
) -> ApprovalResolutionResult:
    """
    Shared atomic approval resolver used by both `owner_app` Today Feed and
    the Meta WhatsApp Business Cloud API webhook.

    Enforces PostgreSQL RLS tenant binding (`bind_session_tenant`) and explicit
    `company_id == tenant_id` scoping.
    """
    res = await _resolve_approval_item_impl(
        db=db,
        tenant_id=tenant_id,
        approval_id=approval_id,
        decision=decision,
        resolved_via=resolved_via,
        reviewer_user_id=reviewer_user_id,
    )
    if res.outcome == ApprovalResolutionOutcome.RESOLVED:
        await invalidate_today_feed_cache(int(tenant_id))
    return res


async def _resolve_approval_item_impl(
    db: Any,
    tenant_id: int,
    approval_id: str,
    decision: ApprovalResolveDecision,
    resolved_via: Literal["owner_app", "whatsapp"] = "owner_app",
    reviewer_user_id: Optional[int] = None,
) -> ApprovalResolutionResult:
    session = _unwrap_session(db)
    company_id = int(tenant_id)
    await bind_session_tenant(session, company_id)

    clean_id = str(approval_id or "").strip()
    svc = OwnerTodayService(db, company_id=company_id)

    # Resolve fallback reviewer_user_id to company admin if caller didn't supply one
    effective_reviewer_id = reviewer_user_id
    if effective_reviewer_id is None:
        from models.user import User, UserRole

        effective_reviewer_id = (
            await session.execute(
                select(User.id)
                .where(
                    User.company_id == company_id,
                    User.is_active.is_(True),
                    User.role == UserRole.COMPANY_ADMIN,
                )
                .limit(1)
            )
        ).scalar_one_or_none()

    # Case A: Non-UUID synthetic GPS / Settlement action cards
    if clean_id.startswith("gps_alert:"):
        try:
            alert_id = int(clean_id.split(":", 1)[1])
        except (ValueError, IndexError):
            return ApprovalResolutionResult(
                outcome=ApprovalResolutionOutcome.NOT_FOUND,
                approval_id=clean_id,
                decision=decision,
                resolved_via=resolved_via,
            )
        alert = (
            await session.execute(
                select(LocationAlert).where(
                    LocationAlert.id == alert_id,
                    LocationAlert.company_id == company_id,
                )
            )
        ).scalar_one_or_none()
        if alert is None:
            return ApprovalResolutionResult(
                outcome=ApprovalResolutionOutcome.NOT_FOUND,
                approval_id=clean_id,
                decision=decision,
                resolved_via=resolved_via,
            )
        if alert.is_resolved:
            return ApprovalResolutionResult(
                outcome=ApprovalResolutionOutcome.ALREADY_RESOLVED,
                approval_id=clean_id,
                decision=decision,
                resolved_via=resolved_via,
                existing_status="RESOLVED",
            )
        await svc._resolve_gps_alert(
            clean_id=clean_id,
            decision=decision,
            reviewer_user_id=effective_reviewer_id or 0,
        )
        return ApprovalResolutionResult(
            outcome=ApprovalResolutionOutcome.RESOLVED,
            approval_id=clean_id,
            decision=decision,
            resolved_via=resolved_via,
            item_summary="GPS alert",
        )

    if clean_id.startswith("silent_gps:"):
        try:
            vehicle_id = int(clean_id.split(":", 1)[1])
        except (ValueError, IndexError):
            return ApprovalResolutionResult(
                outcome=ApprovalResolutionOutcome.NOT_FOUND,
                approval_id=clean_id,
                decision=decision,
                resolved_via=resolved_via,
            )
        veh = (
            await session.execute(
                select(Vehicle).where(
                    Vehicle.id == vehicle_id,
                    Vehicle.company_id == company_id,
                )
            )
        ).scalar_one_or_none()
        if veh is None:
            return ApprovalResolutionResult(
                outcome=ApprovalResolutionOutcome.NOT_FOUND,
                approval_id=clean_id,
                decision=decision,
                resolved_via=resolved_via,
            )
        await svc._resolve_silent_gps(
            clean_id=clean_id,
            decision=decision,
            reviewer_user_id=effective_reviewer_id or 0,
        )
        return ApprovalResolutionResult(
            outcome=ApprovalResolutionOutcome.RESOLVED,
            approval_id=clean_id,
            decision=decision,
            resolved_via=resolved_via,
            item_summary=f"{veh.registration_number} GPS alert",
        )

    if clean_id.startswith("settlement:"):
        try:
            trip_id = int(clean_id.split(":", 1)[1])
        except (ValueError, IndexError):
            return ApprovalResolutionResult(
                outcome=ApprovalResolutionOutcome.NOT_FOUND,
                approval_id=clean_id,
                decision=decision,
                resolved_via=resolved_via,
            )
        trip = (
            await session.execute(
                select(Trip).where(
                    Trip.id == trip_id,
                    Trip.company_id == company_id,
                )
            )
        ).scalar_one_or_none()
        if trip is None:
            return ApprovalResolutionResult(
                outcome=ApprovalResolutionOutcome.NOT_FOUND,
                approval_id=clean_id,
                decision=decision,
                resolved_via=resolved_via,
            )
        existing_res = (
            await session.execute(
                select(FindingResolution).where(
                    FindingResolution.company_id == company_id,
                    FindingResolution.finding_key == f"today:SETTLEMENT_READY:{trip.id}",
                )
            )
        ).scalar_one_or_none()
        if existing_res is not None and existing_res.status == "RESOLVED":
            return ApprovalResolutionResult(
                outcome=ApprovalResolutionOutcome.ALREADY_RESOLVED,
                approval_id=clean_id,
                decision=decision,
                resolved_via=resolved_via,
                existing_status="RESOLVED",
                should_send_settlement_slip=False,
                trip_id=trip.id,
            )

        if decision == "APPROVE":
            from services.settlement_slip_service import finalize_trip_khata_settlement

            reviewer_label = (
                f"user_{effective_reviewer_id}" if effective_reviewer_id else resolved_via
            )
            await finalize_trip_khata_settlement(
                session,
                company_id,
                trip.id,
                reviewer_label=reviewer_label,
            )

        await svc._resolve_settlement(
            clean_id=clean_id,
            decision=decision,
            reviewer_user_id=effective_reviewer_id or 0,
        )
        return ApprovalResolutionResult(
            outcome=ApprovalResolutionOutcome.RESOLVED,
            approval_id=clean_id,
            decision=decision,
            resolved_via=resolved_via,
            item_summary=f"Trip {trip.trip_id} settlement",
            should_send_settlement_slip=(decision == "APPROVE"),
            trip_id=trip.id,
        )

    if clean_id.startswith("gps_dropout:"):
        parts = clean_id.split(":", 2)
        try:
            trip_id_int = int(parts[1])
        except (ValueError, IndexError):
            return ApprovalResolutionResult(
                outcome=ApprovalResolutionOutcome.NOT_FOUND,
                approval_id=clean_id,
                decision=decision,
                resolved_via=resolved_via,
            )
        trigger_reason = parts[2].strip().upper() if len(parts) > 2 and parts[2].strip() else None
        trip = (
            await session.execute(
                select(Trip).where(
                    Trip.id == trip_id_int,
                    Trip.company_id == company_id,
                )
            )
        ).scalar_one_or_none()
        if trip is None:
            return ApprovalResolutionResult(
                outcome=ApprovalResolutionOutcome.NOT_FOUND,
                approval_id=clean_id,
                decision=decision,
                resolved_via=resolved_via,
            )
        finding_key = (
            f"gps_dropout:{trip.id}:{trigger_reason}"
            if trigger_reason
            else f"gps_dropout:{trip.id}"
        )
        await svc._upsert_finding_resolution(
            finding_key=finding_key,
            domain="trip",
            entity_type="trip",
            entity_id=str(trip.id),
            res_status="RESOLVED" if decision == "APPROVE" else "SNOOZED",
            reviewer_user_id=effective_reviewer_id or 0,
            note=f"GPS dropout {decision} via {resolved_via}",
            snooze_hours=int(settings.GPS_DROPOUT_COOLDOWN_HOURS),
        )
        return ApprovalResolutionResult(
            outcome=ApprovalResolutionOutcome.RESOLVED,
            approval_id=clean_id,
            decision=decision,
            resolved_via=resolved_via,
            item_summary=f"Trip {trip.trip_id} GPS alert",
        )

    # Case B: Copilot Approval Queue UUID
    try:
        item_uuid = uuid.UUID(clean_id)
    except (ValueError, TypeError):
        return ApprovalResolutionResult(
            outcome=ApprovalResolutionOutcome.NOT_FOUND,
            approval_id=clean_id,
            decision=decision,
            resolved_via=resolved_via,
        )

    stmt = select(CopilotApprovalQueueItem).where(
        CopilotApprovalQueueItem.id == item_uuid,
        CopilotApprovalQueueItem.company_id == company_id,
    )
    bind = session.get_bind()
    if bind is not None and bind.dialect.name != "sqlite":
        stmt = stmt.with_for_update()

    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        return ApprovalResolutionResult(
            outcome=ApprovalResolutionOutcome.NOT_FOUND,
            approval_id=clean_id,
            decision=decision,
            resolved_via=resolved_via,
        )
    if row.status != "PENDING":
        return ApprovalResolutionResult(
            outcome=ApprovalResolutionOutcome.ALREADY_RESOLVED,
            approval_id=clean_id,
            decision=decision,
            resolved_via=resolved_via,
            existing_status=row.status,
        )

    item_summary = await _build_queue_item_summary(session, company_id, row)
    q_svc = ApprovalQueueService(db, company_id=company_id)

    if decision == "HOLD":
        await q_svc.reject_item(
            item_id=str(row.id),
            reviewer_user_id=effective_reviewer_id,
            rejection_reason=f"HELD: Held by owner via {resolved_via}",
        )
        return ApprovalResolutionResult(
            outcome=ApprovalResolutionOutcome.RESOLVED,
            approval_id=clean_id,
            decision=decision,
            resolved_via=resolved_via,
            item_summary=item_summary,
        )

    if decision == "APPROVE":
        if row.submission_type == "FUEL_RECEIPT":
            payload = dict(row.draft_payload or {})
            has_vehicle = (
                payload.get("vehicle_id")
                or payload.get("matched_vehicle_id")
                or row.vehicle_id
            ) is not None
            has_liters = (
                payload.get("liters") is not None
                or (
                    payload.get("amount_inr") is not None
                    and payload.get("rate_per_liter") is not None
                )
            )
            if has_vehicle and has_liters:
                await q_svc.approve_item(
                    item_id=str(row.id),
                    reviewer_user_id=effective_reviewer_id,
                    overrides={"resolved_via": resolved_via},
                )
            else:
                await svc._mark_queue_item_approved_minimal(
                    row=row,
                    reviewer_user_id=effective_reviewer_id,
                    resolved_via=resolved_via,
                )
        else:
            await q_svc.approve_item(
                item_id=str(row.id),
                reviewer_user_id=effective_reviewer_id,
                overrides={"resolved_via": resolved_via},
            )

        card_type = svc._classify_queue_card_type(row)
        raw_trip_id = row.trip_id or (row.draft_payload or {}).get("trip_id")
        should_send_slip = False
        resolved_trip_id_int: Optional[int] = None
        if card_type == "SETTLEMENT_READY" and raw_trip_id is not None:
            try:
                resolved_trip_id_int = int(raw_trip_id)
            except (TypeError, ValueError):
                resolved_trip_id_int = None

        if card_type == "SETTLEMENT_READY" and resolved_trip_id_int is not None:
            from services.settlement_slip_service import finalize_trip_khata_settlement

            reviewer_label = (
                f"user_{effective_reviewer_id}" if effective_reviewer_id else resolved_via
            )
            await finalize_trip_khata_settlement(
                session,
                company_id,
                resolved_trip_id_int,
                reviewer_label=reviewer_label,
            )
            await svc._upsert_finding_resolution(
                finding_key=f"today:SETTLEMENT_READY:{resolved_trip_id_int}",
                domain="trip",
                entity_type="trip",
                entity_id=str(resolved_trip_id_int),
                res_status="RESOLVED",
                reviewer_user_id=effective_reviewer_id or 0,
                note=f"Settlement APPROVE via {resolved_via}",
            )
            should_send_slip = True

        return ApprovalResolutionResult(
            outcome=ApprovalResolutionOutcome.RESOLVED,
            approval_id=clean_id,
            decision=decision,
            resolved_via=resolved_via,
            item_summary=item_summary,
            should_send_settlement_slip=should_send_slip,
            trip_id=resolved_trip_id_int,
        )

    # ACKNOWLEDGE
    if row.submission_type in ("INCIDENT_REPORT", "TRIP_UPDATE"):
        await q_svc.approve_item(
            item_id=str(row.id),
            reviewer_user_id=effective_reviewer_id,
            overrides={"resolved_via": resolved_via},
        )
    else:
        await svc._mark_queue_item_approved_minimal(
            row=row,
            reviewer_user_id=effective_reviewer_id,
            resolved_via=resolved_via,
        )
    return ApprovalResolutionResult(
        outcome=ApprovalResolutionOutcome.RESOLVED,
        approval_id=clean_id,
        decision=decision,
        resolved_via=resolved_via,
        item_summary=item_summary,
    )


class OwnerTodayService:
    """Tenant-isolated aggregator and resolver for the Owner App 'Today' Action Feed."""

    def __init__(self, uow_or_db: Any, company_id: int):
        self.uow = uow_or_db
        self.session: AsyncSession = _unwrap_session(uow_or_db)
        self.company_id: int = int(company_id)

    async def _ensure_rls(self) -> None:
        await bind_session_tenant(self.session, self.company_id)

    async def _compute_leaks_caught_mtd_inr(self, month_start: datetime) -> int:
        total = 0.0

        # 1. Held / rejected fuel items in copilot_approval_queue this calendar month
        q_rows = (
            await self.session.execute(
                select(
                    CopilotApprovalQueueItem.rupee_impact_inr,
                    CopilotApprovalQueueItem.audit_metadata,
                    CopilotApprovalQueueItem.audit_flags,
                    CopilotApprovalQueueItem.draft_payload,
                ).where(
                    CopilotApprovalQueueItem.company_id == self.company_id,
                    CopilotApprovalQueueItem.submission_type == "FUEL_RECEIPT",
                    CopilotApprovalQueueItem.status.in_(("REJECTED", "HOLD")),
                    func.coalesce(
                        CopilotApprovalQueueItem.reviewed_at,
                        CopilotApprovalQueueItem.created_at,
                    )
                    >= month_start,
                )
            )
        ).all()
        for rupee_impact_col, audit_meta_col, audit_flags_col, draft_payload_col in q_rows:
            payload = draft_payload_col or {}
            if rupee_impact_col and rupee_impact_col > 0:
                amt = rupee_impact_col
            elif audit_meta_col is not None and not audit_flags_col:
                amt = 0
            else:
                amt = (
                    payload.get("rupee_impact_inr")
                    or payload.get("rupee_impact")
                    or payload.get("amount_inr")
                    or payload.get("amount")
                    or 0
                )
            total += float(_safe_int_rupees(amt))

        # 2. Combined aggregate query for rejected fuel expenses, optional ghost tolls, and vehicle impacts
        exp_subq = (
            select(func.coalesce(func.sum(Expense.amount), 0.0))
            .where(
                Expense.company_id == self.company_id,
                Expense.category == ExpenseCategory.FUEL,
                Expense.status == ExpenseStatus.REJECTED,
                Expense.expense_date >= month_start,
            )
            .scalar_subquery()
        )
        if settings.FASTAG_ENABLED:
            ghost_subq = (
                select(func.coalesce(func.sum(FastagTollTransaction.toll_amount_inr), 0.0))
                .where(
                    FastagTollTransaction.company_id == self.company_id,
                    FastagTollTransaction.reconciliation_status == "GHOST_TOLL",
                    FastagTollTransaction.crossed_at >= month_start,
                )
                .scalar_subquery()
            )
        else:
            ghost_subq = literal(0.0)

        veh_id_subq = select(cast(Vehicle.id, String)).where(Vehicle.company_id == self.company_id)
        fie_subq = (
            select(func.coalesce(func.sum(FinancialImpact.estimated_financial_exposure), 0.0))
            .where(
                FinancialImpact.entity_type == EntityTypeEnum.TRUCK,
                FinancialImpact.entity_id.in_(veh_id_subq),
                FinancialImpact.created_at >= month_start,
            )
            .scalar_subquery()
        )

        exp_sum, ghost_sum, fie_sum = (
            await self.session.execute(select(exp_subq, ghost_subq, fie_subq))
        ).one()
        total += float(exp_sum or 0.0) + float(ghost_sum or 0.0) + float(fie_sum or 0.0)

        return max(0, int(round(total)))

    def _classify_queue_card_type(self, row: CopilotApprovalQueueItem) -> TodayCardType:
        payload = row.draft_payload or {}
        explicit = str(payload.get("card_type") or "").strip().upper()
        if explicit in ("FUEL_LEAK", "GPS_DROPOUT", "SETTLEMENT_READY"):
            return explicit  # type: ignore[return-value]

        sub_type = (row.submission_type or "").strip().upper()
        if sub_type == "FUEL_RECEIPT":
            return "FUEL_LEAK"
        if sub_type == "POD_UPLOAD":
            return "SETTLEMENT_READY"

        haystack = " ".join(
            str(payload.get(k) or "")
            for k in ("category", "issue_type", "description", "note", "remarks", "title")
        ).lower()
        if any(tok in haystack for tok in ("fuel", "diesel", "petrol", "leak", "bill")):
            return "FUEL_LEAK"
        if any(tok in haystack for tok in ("settle", "khata", "pod", "payout", "balance")):
            return "SETTLEMENT_READY"
        return "GPS_DROPOUT"

    def _build_queue_explanation(
        self,
        *,
        card_type: TodayCardType,
        row: CopilotApprovalQueueItem,
        vehicle: Optional[Vehicle],
        trip: Optional[Trip],
        rupee_impact: int,
    ) -> str:
        if row.explanation and row.explanation.strip():
            return " ".join(row.explanation.strip().split())[:220]
        payload = row.draft_payload or {}
        for key in ("explanation", "reason", "description", "remarks", "note"):
            val = payload.get(key)
            if isinstance(val, str) and val.strip():
                return " ".join(val.strip().split())[:220]

        if card_type == "FUEL_LEAK":
            liters = payload.get("liters")
            pump = payload.get("pump_name") or payload.get("station")
            gps_match = str(payload.get("gps_match") or "").lower()
            parts: List[str] = []
            if gps_match == "location_mismatch":
                parts.append("Receipt GPS location mismatches truck telemetry")
            if liters is not None:
                try:
                    liters_f = float(liters)
                    if vehicle and vehicle.tank_capacity and liters_f > float(vehicle.tank_capacity):
                        parts.append(
                            f"Claimed {liters_f:.0f}L exceeds tank capacity ({vehicle.tank_capacity:.0f}L)"
                        )
                    elif (
                        trip
                        and trip.planned_fuel_liters
                        and liters_f > float(trip.planned_fuel_liters) * 1.15
                    ):
                        parts.append(
                            f"Claimed {liters_f:.0f}L vs planned {float(trip.planned_fuel_liters):.0f}L"
                        )
                    else:
                        parts.append(f"{liters_f:.1f}L diesel claim")
                except (TypeError, ValueError):
                    pass
            if pump:
                parts.append(f"at {pump}")
            if parts:
                return ". ".join(parts)[:220]
            return f"Fuel bill ₹{rupee_impact:,} awaiting verification."

        if card_type == "SETTLEMENT_READY":
            trip_ref = trip.trip_id if trip else "trip"
            return f"POD uploaded for {trip_ref} — ready for settlement confirmation."

        return "Driver submission / route exception requires your review."

    async def _resolve_evidence_url(
        self,
        doc_by_id: Dict[str, Document],
        doc_id: Optional[str],
    ) -> Optional[str]:
        if not doc_id:
            return None
        doc = doc_by_id.get(str(doc_id))
        if doc is None or not doc.storage_path:
            return None
        try:
            url = await storage_service.create_preview_signed_url_async(
                doc.storage_path,
                expected_company_id=self.company_id,
            )
            return url or doc.storage_path
        except Exception as exc:
            logger.warning("Could not sign evidence URL for doc %s: %s", doc_id, exc)
            return None

    async def get_today_feed(self) -> TodayFeedResponse:
        cached_resp = await _get_cached_today_feed(self.company_id)
        if cached_resp is not None:
            return cached_resp

        t_start = time.perf_counter()
        await self._ensure_rls()
        t_rls = time.perf_counter()

        now = datetime.now(timezone.utc)
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

        # --- Fleet & Active Trip Counts (single combined scalar query) ---
        total_trucks_subq = (
            select(func.count(Vehicle.id))
            .where(
                Vehicle.company_id == self.company_id,
                Vehicle.status == VehicleStatus.ACTIVE,
            )
            .scalar_subquery()
        )
        active_trucks_subq = (
            select(func.count(func.distinct(Trip.vehicle_id)))
            .where(
                Trip.company_id == self.company_id,
                Trip.status.in_(_ACTIVE_TRIP_STATUSES),
                Trip.vehicle_id.isnot(None),
            )
            .scalar_subquery()
        )
        raw_total, raw_active = (
            await self.session.execute(select(total_trucks_subq, active_trucks_subq))
        ).one()
        total_trucks = int(raw_total or 0)
        active_trucks = int(raw_active or 0)
        t_counts = time.perf_counter()

        leaks_caught_mtd_inr = await self._compute_leaks_caught_mtd_inr(month_start)
        t_leaks = time.perf_counter()

        # --- 1. Pending Copilot Approval Queue Items (single JOIN query, noload cascades) ---
        queue_joined_rows = (
            await self.session.execute(
                select(CopilotApprovalQueueItem, Driver, Vehicle, Trip)
                .outerjoin(
                    Driver,
                    and_(
                        Driver.id == CopilotApprovalQueueItem.driver_id,
                        Driver.company_id == self.company_id,
                    ),
                )
                .outerjoin(
                    Vehicle,
                    and_(
                        Vehicle.id == CopilotApprovalQueueItem.vehicle_id,
                        Vehicle.company_id == self.company_id,
                    ),
                )
                .outerjoin(
                    Trip,
                    and_(
                        Trip.id == CopilotApprovalQueueItem.trip_id,
                        Trip.company_id == self.company_id,
                    ),
                )
                .options(noload("*"))
                .where(
                    CopilotApprovalQueueItem.company_id == self.company_id,
                    CopilotApprovalQueueItem.status == "PENDING",
                )
                .order_by(CopilotApprovalQueueItem.created_at.desc())
                .limit(50)
            )
        ).all()
        queue_rows = [row for row, _, _, _ in queue_joined_rows]

        doc_uuids: List[uuid.UUID] = []
        for r in queue_rows:
            if r.attachment_document_id:
                try:
                    doc_uuids.append(uuid.UUID(str(r.attachment_document_id)))
                except (ValueError, TypeError):
                    pass

        docs_by_id: Dict[str, Document] = {}
        if doc_uuids:
            doc_rows = (
                await self.session.execute(
                    select(Document)
                    .options(noload("*"))
                    .where(
                        Document.company_id == self.company_id,
                        Document.id.in_(doc_uuids),
                    )
                )
            ).scalars().all()
            docs_by_id = {str(doc.id): doc for doc in doc_rows}
        t_queue_db = time.perf_counter()

        # Batch-sign all queue attachment evidence URLs in one cached/batched call
        signed_evidence_by_path: Dict[str, Optional[str]] = {}
        unique_evidence_paths = list(
            {
                doc.storage_path
                for doc in docs_by_id.values()
                if doc.storage_path
            }
        )
        if unique_evidence_paths:
            signed_evidence_by_path = await storage_service.create_preview_signed_urls_batch_async(
                unique_evidence_paths,
                expected_company_id=self.company_id,
            )
        t_sign = time.perf_counter()

        # Track sortable (rupee_impact, timestamp, TodayActionCard)
        sortable_cards: List[Tuple[int, float, TodayActionCard]] = []
        queued_trip_ids = {r.trip_id for r in queue_rows if r.trip_id}
        queued_vehicle_ids = {r.vehicle_id for r in queue_rows if r.vehicle_id}

        for row, drv, veh, trp in queue_joined_rows:
            payload = row.draft_payload or {}
            card_type = self._classify_queue_card_type(row)
            if row.rupee_impact_inr and row.rupee_impact_inr > 0:
                rupee_impact = int(row.rupee_impact_inr)
            elif row.audit_metadata is not None and not row.audit_flags:
                rupee_impact = 0
            else:
                rupee_impact = _safe_int_rupees(
                    payload.get("rupee_impact_inr")
                    or payload.get("rupee_impact")
                    or payload.get("amount_inr")
                    or payload.get("estimated_financial_exposure")
                    or payload.get("net_payable")
                    or payload.get("amount")
                )

            title_parts: List[str] = []
            if veh and veh.registration_number:
                title_parts.append(veh.registration_number)
            elif payload.get("vehicle_reg_raw"):
                title_parts.append(str(payload["vehicle_reg_raw"]))
            if drv and drv.name:
                title_parts.append(drv.name)
            if rupee_impact > 0:
                title_parts.append(f"₹{rupee_impact:,}")
            title = " • ".join(title_parts) if title_parts else "Pending Approval"

            explanation = self._build_queue_explanation(
                card_type=card_type,
                row=row,
                vehicle=veh,
                trip=trp,
                rupee_impact=rupee_impact,
            )
            evidence_url: Optional[str] = None
            if row.attachment_document_id:
                doc = docs_by_id.get(str(row.attachment_document_id))
                if doc is not None and doc.storage_path:
                    evidence_url = signed_evidence_by_path.get(doc.storage_path) or doc.storage_path
            created_ts = (_to_utc(row.created_at) or now).timestamp()

            sortable_cards.append(
                (
                    rupee_impact,
                    created_ts,
                    TodayActionCard(
                        id=str(row.id),
                        card_type=card_type,
                        title=title,
                        explanation=explanation,
                        rupee_impact=rupee_impact,
                        evidence_url=evidence_url,
                        driver_phone=drv.phone_number if drv else None,
                    ),
                )
            )

        # --- 2. Active Unacknowledged GPS Dropouts (Conditions A-D + LocationAlert + Light SILENT_GPS) ---
        all_active_trips = (
            await self.session.execute(
                select(Trip)
                .options(
                    joinedload(Trip.vehicle).options(noload("*")),
                    joinedload(Trip.driver).options(noload("*")),
                    noload(Trip.company),
                )
                .execution_options(populate_existing=True)
                .where(
                    Trip.company_id == self.company_id,
                    Trip.status.in_(_ACTIVE_TRIP_STATUSES),
                )
                .order_by(
                    func.coalesce(Trip.actual_start_time, Trip.planned_start_time).desc(),
                    Trip.id.desc(),
                )
            )
        ).scalars().unique().all()

        vcl_latest_by_vid: Dict[int, datetime] = {}
        dropout_evals: Dict[int, GpsDropoutEvaluation] = (
            await evaluate_company_gps_dropouts(
                self.session,
                self.company_id,
                trips=all_active_trips,
                now=now,
                prefetched_pending_rows=queue_rows,
                out_vcl_latest_by_vid=vcl_latest_by_vid,
            )
            if all_active_trips
            else {}
        )
        t_gps = time.perf_counter()

        seen_gps_vehicle_ids: set[int] = set(queued_vehicle_ids)
        trip_by_id_map = {t.id: t for t in all_active_trips}
        for tid, ev in dropout_evals.items():
            trp = trip_by_id_map.get(tid)
            if ev.trigger_reason is not None and trp and trp.vehicle_id is not None:
                seen_gps_vehicle_ids.add(trp.vehicle_id)
            if not ev.is_flagged or not ev.card_id:
                continue
            if tid in queued_trip_ids:
                continue
            sortable_cards.append(
                (
                    0,
                    now.timestamp(),
                    TodayActionCard(
                        id=ev.card_id,
                        card_type="GPS_DROPOUT",
                        title=ev.title,
                        explanation=ev.explanation,
                        rupee_impact=0,
                        evidence_url=None,
                        driver_phone=ev.driver_phone,
                    ),
                )
            )

        # Single JOIN query for unresolved LocationAlerts + Driver + assigned Vehicle
        alert_rows = (
            await self.session.execute(
                select(LocationAlert, Driver, Vehicle)
                .join(
                    Driver,
                    and_(Driver.id == LocationAlert.driver_id, Driver.company_id == self.company_id),
                )
                .outerjoin(
                    Vehicle,
                    and_(
                        Vehicle.assigned_driver_id == Driver.id,
                        Vehicle.company_id == self.company_id,
                    ),
                )
                .options(noload("*"))
                .where(
                    LocationAlert.company_id == self.company_id,
                    LocationAlert.is_resolved.is_(False),
                    LocationAlert.alert_type.in_((AlertType.SIGNAL_LOST, AlertType.GPS_DRIFT)),
                )
                .order_by(LocationAlert.created_at.desc())
                .limit(10)
            )
        ).all()

        for alert, drv, veh in alert_rows:
            if veh:
                seen_gps_vehicle_ids.add(veh.id)
            veh_reg = veh.registration_number if veh else "GPS Unit"
            ts_val = (_to_utc(alert.created_at) or now).timestamp()
            sortable_cards.append(
                (
                    0,
                    ts_val,
                    TodayActionCard(
                        id=f"gps_alert:{alert.id}",
                        card_type="GPS_DROPOUT",
                        title=f"{veh_reg} • {drv.name}",
                        explanation=(alert.details or "GPS signal dropout detected on active route.")[:220],
                        rupee_impact=0,
                        evidence_url=None,
                        driver_phone=drv.phone_number,
                    ),
                )
            )

        t_alerts = time.perf_counter()

        # Lightweight SILENT_GPS evaluation directly from already-fetched active trips + VCL timestamps
        # (never triggers heavy fleet-wide Watchtower recomputation or full Vehicle scans)
        active_silent_candidates: List[Tuple[Trip, Vehicle, Optional[Driver], float]] = []
        if all_active_trips:
            missing_vcl_vids = [
                int(t.vehicle_id)
                for t in all_active_trips
                if t.vehicle_id is not None
                and int(t.vehicle_id) not in vcl_latest_by_vid
                and int(t.vehicle_id) not in seen_gps_vehicle_ids
            ]
            if missing_vcl_vids:
                hist_locs = (
                    await self.session.execute(
                        select(
                            VehicleLocation.vehicle_id,
                            func.max(VehicleLocation.timestamp),
                        )
                        .where(
                            VehicleLocation.company_id == self.company_id,
                            VehicleLocation.vehicle_id.in_(missing_vcl_vids),
                        )
                        .group_by(VehicleLocation.vehicle_id)
                    )
                ).all()
                for vid_val, ts_val in hist_locs:
                    norm_ts = _to_utc(ts_val)
                    if norm_ts and vid_val is not None:
                        vcl_latest_by_vid[int(vid_val)] = norm_ts

            checked_vids: set[int] = set()
            for trp in all_active_trips:
                if trp.vehicle_id is None or trp.vehicle is None:
                    continue
                vid = int(trp.vehicle_id)
                if vid in checked_vids or vid in seen_gps_vehicle_ids:
                    continue
                checked_vids.add(vid)
                ref_ts = (
                    vcl_latest_by_vid.get(vid)
                    or _to_utc(trp.actual_start_time)
                    or _to_utc(trp.planned_start_time)
                )
                if ref_ts is None:
                    continue
                silent_hours = (now - ref_ts).total_seconds() / 3600.0
                if silent_hours > _SILENT_GPS_HOURS:
                    active_silent_candidates.append((trp, trp.vehicle, trp.driver, silent_hours))

        if active_silent_candidates:
            silent_keys = [f"watchtower:SILENT_GPS:{veh.id}" for _, veh, _, _ in active_silent_candidates]
            res_map = await fetch_resolutions_by_keys(
                session=self.session,
                company_id=self.company_id,
                finding_keys=silent_keys,
            )
            for trp, veh, drv, silent_hours in active_silent_candidates:
                fkey = f"watchtower:SILENT_GPS:{veh.id}"
                res = res_map.get(fkey)
                if res is not None:
                    ev = evaluate_resolution_state(res, now=now, wrap_for_llm=False)
                    if ev["state"] == "suppressed":
                        continue
                seen_gps_vehicle_ids.add(veh.id)
                reg = veh.registration_number
                title = f"{reg} • {drv.name}" if drv else reg
                sortable_cards.append(
                    (
                        0,
                        now.timestamp(),
                        TodayActionCard(
                            id=f"silent_gps:{veh.id}",
                            card_type="GPS_DROPOUT",
                            title=title,
                            explanation=(
                                f"Vehicle {reg} on active trip {trp.trip_id} has sent no telemetry "
                                f"ping for {int(round(silent_hours))} hours."
                            )[:220],
                            rupee_impact=0,
                            evidence_url=None,
                            driver_phone=drv.phone_number if drv else None,
                        ),
                    )
                )
        t_watchtower = time.perf_counter()

        # --- 3. Completed Trips with POD Ready for Settlement ---
        t_pre_settle = time.perf_counter()
        completed_pod_trips = (
            await self.session.execute(
                select(Trip, ProofOfDelivery)
                .join(
                    ProofOfDelivery,
                    and_(
                        ProofOfDelivery.trip_id == Trip.id,
                        ProofOfDelivery.company_id == self.company_id,
                    ),
                )
                .options(
                    joinedload(Trip.vehicle).options(noload("*")),
                    joinedload(Trip.driver).options(noload("*")),
                    noload(Trip.company),
                    noload(ProofOfDelivery.trip),
                    noload(ProofOfDelivery.driver),
                )
                .execution_options(populate_existing=True)
                .where(
                    Trip.company_id == self.company_id,
                    Trip.status == TripStatus.COMPLETED,
                )
                .order_by(func.coalesce(Trip.actual_end_time, ProofOfDelivery.created_at).desc())
                .limit(10)
            )
        ).unique().all()

        if completed_pod_trips:
            cand_trip_ids = [t.id for t, _ in completed_pod_trips if t.id not in queued_trip_ids]
            if cand_trip_ids:
                settlement_keys = [f"today:SETTLEMENT_READY:{tid}" for tid in cand_trip_ids]
                settlement_res_map = await fetch_resolutions_by_keys(
                    session=self.session,
                    company_id=self.company_id,
                    finding_keys=settlement_keys,
                )

                # SQL GROUP BY aggregates avoid loading raw expense/advance/payment rows over TLS
                exp_rows = (
                    await self.session.execute(
                        select(
                            Expense.trip_id,
                            func.coalesce(
                                func.sum(func.coalesce(Expense.approved_amount, Expense.amount, 0.0)),
                                0.0,
                            ),
                        )
                        .where(
                            Expense.company_id == self.company_id,
                            Expense.trip_id.in_(cand_trip_ids),
                            Expense.status == ExpenseStatus.APPROVED,
                        )
                        .group_by(Expense.trip_id)
                    )
                ).all()
                approved_exp_by_tid = {int(tid): float(amt or 0.0) for tid, amt in exp_rows if tid is not None}

                adv_rows = (
                    await self.session.execute(
                        select(
                            DriverAdvance.trip_id,
                            func.coalesce(
                                func.sum(func.coalesce(DriverAdvance.disbursed_amount, DriverAdvance.amount, 0.0)),
                                0.0,
                            ),
                        )
                        .where(
                            DriverAdvance.company_id == self.company_id,
                            DriverAdvance.trip_id.in_(cand_trip_ids),
                        )
                        .group_by(DriverAdvance.trip_id)
                    )
                ).all()
                adv_by_tid = {int(tid): float(amt or 0.0) for tid, amt in adv_rows if tid is not None}

                pay_rows = (
                    await self.session.execute(
                        select(
                            PaymentTransaction.trip_id,
                            func.coalesce(func.sum(func.coalesce(PaymentTransaction.net_amount, 0.0)), 0.0),
                        )
                        .where(
                            PaymentTransaction.company_id == self.company_id,
                            PaymentTransaction.trip_id.in_(cand_trip_ids),
                            PaymentTransaction.transaction_type.in_(
                                (
                                    PaymentTransactionType.DRIVER_SETTLEMENT,
                                    PaymentTransactionType.EXPENSE_REIMBURSEMENT,
                                )
                            ),
                            PaymentTransaction.status == PaymentLifecycleStatus.COMPLETED,
                        )
                        .group_by(PaymentTransaction.trip_id)
                    )
                ).all()
                settled_by_tid = {int(tid): float(amt or 0.0) for tid, amt in pay_rows if tid is not None}

                for t, pod in completed_pod_trips:
                    if t.id in queued_trip_ids:
                        continue
                    res = settlement_res_map.get(f"today:SETTLEMENT_READY:{t.id}")
                    if res is not None:
                        ev = evaluate_resolution_state(res, now=now, wrap_for_llm=False)
                        if ev["state"] == "suppressed":
                            continue

                    approved_exp = approved_exp_by_tid.get(t.id, 0.0)
                    adv_total = adv_by_tid.get(t.id, 0.0)
                    settled_total = settled_by_tid.get(t.id, 0.0)
                    net_payable = round(approved_exp - adv_total - settled_total, 2)
                    if abs(net_payable) < 1.0:
                        continue

                    impact = max(0, int(round(abs(net_payable))))
                    veh_reg = t.vehicle.registration_number if t.vehicle else "Trip"
                    drv_name = t.driver.name if t.driver else "Driver"
                    drv_phone = t.driver.phone_number if t.driver else None
                    end_ts = (_to_utc(t.actual_end_time or pod.created_at) or now).timestamp()
                    direction_label = "Payable" if net_payable >= 0 else "Recoverable"
                    sortable_cards.append(
                        (
                            impact,
                            end_ts,
                            TodayActionCard(
                                id=f"settlement:{t.id}",
                                card_type="SETTLEMENT_READY",
                                title=f"{veh_reg} • {drv_name} • ₹{impact:,}",
                                explanation=(
                                    f"Trip {t.trip_id} POD verified. Approved ₹{approved_exp:,.0f} "
                                    f"- Advance ₹{adv_total:,.0f} = {direction_label} ₹{impact:,}."
                                ),
                                rupee_impact=impact,
                                evidence_url=None,
                                driver_phone=drv_phone,
                            ),
                        )
                    )

        # --- 4. Open Vehicle Compliance Expiry Alerts (hidden while snoozed unless EXPIRED) ---
        compliance_rows = (
            await self.session.execute(
                select(ComplianceAlert, Vehicle)
                .join(
                    Vehicle,
                    and_(
                        Vehicle.id == ComplianceAlert.vehicle_id,
                        Vehicle.company_id == self.company_id,
                    ),
                )
                .where(
                    ComplianceAlert.org_id == self.company_id,
                    ComplianceAlert.status != "RESOLVED",
                    or_(
                        ComplianceAlert.status == "EXPIRED",
                        ComplianceAlert.snoozed_until.is_(None),
                        ComplianceAlert.snoozed_until <= now,
                    ),
                )
                .order_by(ComplianceAlert.days_remaining.asc(), ComplianceAlert.created_at.desc())
                .limit(25)
            )
        ).all()

        open_compliance_alerts = [alert for alert, _ in compliance_rows]
        for alert, veh in compliance_rows:
            doc_label = COMPLIANCE_DOC_MAP.get(alert.doc_type, (None, None, alert.doc_type.title()))[2]
            created_ts = (_to_utc(alert.created_at) or now).timestamp()
            sortable_cards.append(
                (
                    0,
                    created_ts,
                    TodayActionCard(
                        id=f"compliance:{alert.id}",
                        card_type="COMPLIANCE_EXPIRY",
                        title=f"{veh.registration_number} • {doc_label} Renewal",
                        explanation=alert.message[:220],
                        rupee_impact=0,
                        evidence_url=None,
                        driver_phone=None,
                        vehicle_id=alert.vehicle_id,
                        doc_type=alert.doc_type,
                        expiry_date=alert.expiry_date.isoformat(),
                        days_remaining=alert.days_remaining,
                        severity=alert.severity,
                    ),
                )
            )

        # Sort by rupee_impact DESC, then created_at DESC
        sortable_cards.sort(key=lambda item: (-item[0], -item[1], item[2].id))
        action_cards = [item[2] for item in sortable_cards]

        # --- Active Trips Preview (max 5 most recent active trips; reuse VCL & queue_rows) ---
        active_trips = all_active_trips[:5]
        preview_tids = {t.id for t in active_trips}

        pending_bill_trip_ids: set[int] = {
            int(r.trip_id) for r in queue_rows if r.trip_id is not None and r.trip_id in preview_tids
        }
        if preview_tids:
            pe_tids = (
                await self.session.execute(
                    select(Expense.trip_id)
                    .where(
                        Expense.company_id == self.company_id,
                        Expense.trip_id.in_(preview_tids),
                        Expense.status.in_(
                            (
                                ExpenseStatus.PENDING,
                                ExpenseStatus.SUBMITTED,
                                ExpenseStatus.PENDING_REVIEW,
                                ExpenseStatus.UNDER_REVIEW,
                            )
                        ),
                    )
                    .distinct()
                )
            ).scalars().all()
            pending_bill_trip_ids.update(int(tid) for tid in pe_tids if tid is not None)

        active_trips_preview: List[ActiveTripPreview] = []
        for t in active_trips:
            latest_ts = (
                vcl_latest_by_vid.get(t.vehicle_id) if t.vehicle_id is not None else None
            )
            if latest_ts is None and t.driver and t.driver.last_location_at:
                latest_ts = _to_utc(t.driver.last_location_at)
            freshness, _ = classify_ping_freshness(latest_ts, now_utc=now)
            dropout_ev = dropout_evals.get(t.id)

            if dropout_ev and dropout_ev.trigger_reason == "STAGNANT_HALT":
                pill: TripStatusPill = "Stopped"
            elif dropout_ev and dropout_ev.trigger_reason in (
                "SILENT_WITH_TOLL",
                "LOCATION_JUMP",
                "DARK_TRUCK",
                "SILENT_NO_PING",
            ):
                pill = "GPS Offline"
            elif freshness in ("OFFLINE", "STALE"):
                pill = "GPS Offline"
            elif t.id in pending_bill_trip_ids:
                pill = "Bill Pending"
            else:
                pill = "On Time"

            veh_num = (
                t.vehicle.registration_number
                if t.vehicle and t.vehicle.registration_number
                else "Unassigned"
            )
            origin = (t.origin_location or "Origin").strip()
            dest = (t.destination_location or "Destination").strip()
            active_trips_preview.append(
                ActiveTripPreview(
                    trip_id=str(t.id),
                    vehicle_number=veh_num,
                    route_label=f"{origin} → {dest}",
                    status_pill=pill,
                )
            )

        pending_count = len(action_cards)
        briefing_audio_url = "/api/v1/copilot/morning-briefing/audio?lang=hinglish"
        compliance_mention = build_urgent_compliance_hinglish_mention(open_compliance_alerts)
        if active_trucks == 0 and pending_count == 0:
            preview_text = "Aaj sab clear hai — koi pending bill ya cash leak nahi mila."
        else:
            bill_word = "item" if pending_count == 1 else "items"
            verb = "hai" if pending_count == 1 else "hain"
            preview_text = (
                f"Aaj {active_trucks} gaadiyaan chal rahi hain, "
                f"{pending_count} {bill_word} action par {verb}."
            )
            if compliance_mention:
                preview_text = f"{preview_text} {compliance_mention}"

        t_end = time.perf_counter()
        total_ms = round((t_end - t_start) * 1000, 1)
        timing_msg = (
            "[today-feed] company=%s total_ms=%s rls_ms=%s counts_ms=%s leaks_ms=%s "
            "queue_db_ms=%s sign_ms=%s gps_ms=%s alerts_ms=%s watchtower_ms=%s "
            "settlement_ms=%s cards=%d trips=%d"
        )
        timing_args = (
            self.company_id,
            total_ms,
            round((t_rls - t_start) * 1000, 1),
            round((t_counts - t_rls) * 1000, 1),
            round((t_leaks - t_counts) * 1000, 1),
            round((t_queue_db - t_leaks) * 1000, 1),
            round((t_sign - t_queue_db) * 1000, 1),
            round((t_gps - t_sign) * 1000, 1),
            round((t_alerts - t_gps) * 1000, 1),
            round((t_watchtower - t_alerts) * 1000, 1),
            round((t_end - t_pre_settle) * 1000, 1),
            pending_count,
            len(active_trips_preview),
        )
        if total_ms > 1500:
            logger.warning(timing_msg, *timing_args)
        else:
            logger.info(timing_msg, *timing_args)

        resp = TodayFeedResponse(
            summary=TodaySummary(
                leaks_caught_mtd_inr=leaks_caught_mtd_inr,
                pending_count=pending_count,
                active_trucks=active_trucks,
                total_trucks=total_trucks,
                briefing_audio_url=briefing_audio_url,
                briefing_preview_text=preview_text,
            ),
            action_cards=action_cards,
            active_trips_preview=active_trips_preview,
        )
        await _set_cached_today_feed(self.company_id, resp)
        return resp

    async def resolve_action_detail(
        self,
        *,
        approval_id: str,
        decision: ApprovalResolveDecision,
        reviewer_user_id: int,
    ) -> ApprovalResolutionResult:
        res = await resolve_approval_item(
            self.uow,
            tenant_id=self.company_id,
            approval_id=approval_id,
            decision=decision,
            resolved_via="owner_app",
            reviewer_user_id=reviewer_user_id,
        )
        if res.outcome == ApprovalResolutionOutcome.NOT_FOUND:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Approval item not found.",
            )
        if res.outcome == ApprovalResolutionOutcome.ALREADY_RESOLVED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Approval item is already '{res.existing_status}'.",
            )
        return res

    async def resolve_action(
        self,
        *,
        approval_id: str,
        decision: ApprovalResolveDecision,
        reviewer_user_id: int,
    ) -> ApprovalResolveResponse:
        res = await self.resolve_action_detail(
            approval_id=approval_id,
            decision=decision,
            reviewer_user_id=reviewer_user_id,
        )
        return ApprovalResolveResponse(status="ok", id=res.approval_id, decision=decision)

    async def _mark_queue_item_approved_minimal(
        self,
        *,
        row: CopilotApprovalQueueItem,
        reviewer_user_id: Optional[int],
        resolved_via: str = "owner_app",
    ) -> None:
        now = datetime.now(timezone.utc)
        created_by_label = (
            f"user_{reviewer_user_id}" if reviewer_user_id is not None else f"system_{resolved_via}"
        )
        op_event = await OperationalEventRepository(self.session).record_in_transaction(
            company_id=self.company_id,
            event_type=EventType.VALIDATION_SUCCEEDED,
            entity_type=EntityType.TRIP if row.trip_id else EntityType.DRIVER,
            entity_id=str(row.trip_id or row.driver_id),
            occurred_at=now,
            capture_method=CaptureMethod.API_INTEGRATION,
            verification_status=OESVerificationStatus.VERIFIED,
            created_by=created_by_label,
            payload={
                "approval_queue_id": str(row.id),
                "submission_type": row.submission_type,
                "resolved_via": resolved_via,
                "details": row.draft_payload or {},
            },
        )
        row.status = "APPROVED"
        row.reviewed_by = reviewer_user_id
        row.reviewed_at = now
        row.committed_entity_type = row.submission_type.lower()
        row.committed_entity_id = str(row.id)
        row.committed_event_id = op_event.id
        await self.session.flush()
        if hasattr(self.uow, "commit"):
            await self.uow.commit()
        else:
            await self.session.commit()

    async def _resolve_gps_alert(
        self,
        *,
        clean_id: str,
        decision: ApprovalResolveDecision,
        reviewer_user_id: int,
    ) -> ApprovalResolveResponse:
        try:
            alert_id = int(clean_id.split(":", 1)[1])
        except (ValueError, IndexError):
            raise HTTPException(status_code=404, detail="Approval item not found.")

        alert = (
            await self.session.execute(
                select(LocationAlert).where(
                    LocationAlert.id == alert_id,
                    LocationAlert.company_id == self.company_id,
                )
            )
        ).scalar_one_or_none()
        if alert is None:
            raise HTTPException(status_code=404, detail="Approval item not found.")

        alert.is_resolved = True
        await self.session.flush()
        if hasattr(self.uow, "commit"):
            await self.uow.commit()
        else:
            await self.session.commit()
        return ApprovalResolveResponse(status="ok", id=clean_id, decision=decision)

    async def _resolve_silent_gps(
        self,
        *,
        clean_id: str,
        decision: ApprovalResolveDecision,
        reviewer_user_id: int,
    ) -> ApprovalResolveResponse:
        try:
            vehicle_id = int(clean_id.split(":", 1)[1])
        except (ValueError, IndexError):
            raise HTTPException(status_code=404, detail="Approval item not found.")

        veh = (
            await self.session.execute(
                select(Vehicle).where(
                    Vehicle.id == vehicle_id,
                    Vehicle.company_id == self.company_id,
                )
            )
        ).scalar_one_or_none()
        if veh is None:
            raise HTTPException(status_code=404, detail="Approval item not found.")

        await self._upsert_finding_resolution(
            finding_key=f"watchtower:SILENT_GPS:{vehicle_id}",
            domain="trip",
            entity_type="vehicle",
            entity_id=str(vehicle_id),
            res_status="RESOLVED" if decision == "APPROVE" else "ACKNOWLEDGED",
            reviewer_user_id=reviewer_user_id,
            note=f"{decision} from Today Action Feed",
        )
        return ApprovalResolveResponse(status="ok", id=clean_id, decision=decision)

    async def _resolve_settlement(
        self,
        *,
        clean_id: str,
        decision: ApprovalResolveDecision,
        reviewer_user_id: int,
    ) -> ApprovalResolveResponse:
        try:
            trip_id = int(clean_id.split(":", 1)[1])
        except (ValueError, IndexError):
            raise HTTPException(status_code=404, detail="Approval item not found.")

        trip = (
            await self.session.execute(
                select(Trip).where(
                    Trip.id == trip_id,
                    Trip.company_id == self.company_id,
                )
            )
        ).scalar_one_or_none()
        if trip is None:
            raise HTTPException(status_code=404, detail="Approval item not found.")

        now = datetime.now(timezone.utc)
        await OperationalEventRepository(self.session).record_in_transaction(
            company_id=self.company_id,
            event_type=EventType.VALIDATION_SUCCEEDED,
            entity_type=EntityType.TRIP,
            entity_id=str(trip.id),
            occurred_at=now,
            capture_method=CaptureMethod.API_INTEGRATION,
            verification_status=OESVerificationStatus.VERIFIED,
            created_by=f"user_{reviewer_user_id}",
            payload={
                "action": "settlement_decision",
                "decision": decision,
                "trip_id": trip.id,
            },
        )
        await self._upsert_finding_resolution(
            finding_key=f"today:SETTLEMENT_READY:{trip.id}",
            domain="trip",
            entity_type="trip",
            entity_id=str(trip.id),
            res_status="RESOLVED" if decision == "APPROVE" else "ACKNOWLEDGED",
            reviewer_user_id=reviewer_user_id,
            note=f"Settlement {decision} from Today Action Feed",
        )
        return ApprovalResolveResponse(status="ok", id=clean_id, decision=decision)

    async def _upsert_finding_resolution(
        self,
        *,
        finding_key: str,
        domain: str,
        entity_type: str,
        entity_id: str,
        res_status: str,
        reviewer_user_id: int,
        note: str,
        snooze_hours: int = 24,
    ) -> None:
        now = datetime.now(timezone.utc)
        existing = (
            await self.session.execute(
                select(FindingResolution).where(
                    FindingResolution.company_id == self.company_id,
                    FindingResolution.finding_key == finding_key,
                )
            )
        ).scalar_one_or_none()

        snooze_until = (
            now + timedelta(hours=snooze_hours)
            if res_status in ("ACKNOWLEDGED", "SNOOZED")
            else None
        )
        if existing:
            existing.status = res_status
            existing.reason_note = note
            existing.snooze_until = snooze_until
            existing.created_by = reviewer_user_id
            existing.updated_at = now
        else:
            self.session.add(
                FindingResolution(
                    id=uuid.uuid4(),
                    company_id=self.company_id,
                    finding_key=finding_key,
                    domain=domain,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    status=res_status,
                    reason_note=note,
                    snooze_until=snooze_until,
                    created_by=reviewer_user_id,
                )
            )
        await self.session.flush()
        if hasattr(self.uow, "commit"):
            await self.uow.commit()
        else:
            await self.session.commit()
