"""
FleetGuard / Vahan — Universal Telematics Ingestion, DLQ & Replay Router
Handles hardware GPS payloads, two-layer dedupe, physics quarantine, DLQ inspection,
deterministic DLQ replay, and projection rebuilds.
"""

from __future__ import annotations

import hmac
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Security, status
from fastapi.security import APIKeyHeader
from pydantic import ValidationError
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from config import Settings, settings as global_settings
from database import bind_session_tenant, get_db, get_read_uow, get_uow
from infrastructure.gps.registry import create_default_registry
from infrastructure.uow import AbstractUnitOfWork
from models.asset_domain import Asset, AssetType
from models.user import User, UserRole
from models.vehicle_domain import Vehicle
from schemas.telematics import NormalizedHardwareEvent, TelematicsBatchResponse
from schemas.telemetry_dlq import (
    DLQFailureStage,
    DLQReplayRequest,
    DLQReplayResponse,
    DLQStatus,
    RebuildProjectionsRequest,
    RebuildProjectionsResponse,
    TelemetryDLQListResponse,
)
from services.auth_service import requires_role
from services.subscription_service import require_feature
from services.location_service import LocationService
from services.telemetry_ingestion_service import (
    DEFAULT_MAX_AGE_DAYS,
    TelemetryIngestionService,
    compute_external_event_key,
    to_utc,
)
from services.telemetry_replay_service import TelemetryReplayService
from services.traccar_service import TraccarService
from services.watchtower_service import WatchtowerService

logger = logging.getLogger("fleetguard.tracking.telematics")

router = APIRouter(
    prefix="/api/v1/tracking/telematics",
    tags=["Hardware Telematics"],
)

dlq_router = APIRouter(
    prefix="/api/v1/telematics",
    tags=["Telematics DLQ & Replay"],
    dependencies=[Depends(require_feature("third_party_integrations"))],
)

_TELEMATICS_MANAGER_ROLES = (
    UserRole.COMPANY_ADMIN,
    UserRole.FLEET_MANAGER,
    UserRole.DISPATCHER,
    UserRole.ACCOUNTANT,
    UserRole.ADMIN,
    UserRole.SUPER_ADMIN,
)

webhook_header = APIKeyHeader(name="X-Telematics-Secret", auto_error=False)


def _get_settings(request: Request) -> Settings:
    app_state = getattr(getattr(request, "app", None), "state", None)
    return getattr(app_state, "settings", global_settings) if app_state else global_settings


def _extract_company_hint(request: Request, item: Any = None) -> Optional[int]:
    """Extract optional company_id from packet payload or X-Company-Id header."""
    raw = None
    if isinstance(item, dict):
        raw = item.get("company_id")
        if raw is None and isinstance(item.get("device"), dict):
            raw = item["device"].get("company_id")
    if raw is None:
        raw = request.headers.get("X-Company-Id")
    if raw is None:
        return None
    try:
        cid = int(raw)
        return cid if cid > 0 else None
    except (TypeError, ValueError):
        return None


def _extract_device_identifier(item: Any) -> str:
    if not isinstance(item, dict):
        return "UNKNOWN"
    device_obj = item.get("device") if isinstance(item.get("device"), dict) else {}
    return str(
        item.get("device_imei")
        or item.get("device_id")
        or item.get("imei")
        or item.get("uniqueId")
        or device_obj.get("uniqueId")
        or device_obj.get("imei")
        or item.get("vehicle_registration")
        or "UNKNOWN"
    ).strip()[:128] or "UNKNOWN"


async def _resolve_and_bind_company(
    db: AsyncSession,
    request: Request,
    item: Any = None,
    *,
    device_ident: Optional[str] = None,
    vehicle_reg: Optional[str] = None,
) -> Optional[int]:
    """
    Resolve company_id from request/payload hint or asset/vehicle lookup and
    immediately bind RLS tenant context (`app.current_company_id`) on `db`.
    """
    hint_cid = _extract_company_hint(request, item)
    if hint_cid is not None:
        await bind_session_tenant(db, hint_cid)
        return hint_cid

    ident = (device_ident or (_extract_device_identifier(item) if isinstance(item, dict) else "")).strip()
    if ident and ident != "UNKNOWN":
        rows = (
            await db.execute(
                select(Asset.company_id).where(
                    or_(Asset.imei == ident, Asset.serial_number == ident),
                    Asset.asset_type == AssetType.GPS_DEVICE,
                )
            )
        ).scalars().all()
        unique_cids = {int(c) for c in rows if c is not None}
        if len(unique_cids) == 1:
            cid = next(iter(unique_cids))
            await bind_session_tenant(db, cid)
            return cid

    reg = (vehicle_reg or (item.get("vehicle_registration") if isinstance(item, dict) else None) or "").strip()
    if reg:
        v_cid = (
            await db.execute(
                select(Vehicle.company_id).where(Vehicle.registration_number == reg).limit(1)
            )
        ).scalar_one_or_none()
        if v_cid is not None:
            cid = int(v_cid)
            await bind_session_tenant(db, cid)
            return cid
    return None


async def _quarantine_malformed_vendor_item(
    db: AsyncSession,
    request: Request,
    raw_item: Any,
    *,
    packet_type: str,
    error_code: str,
    error_detail: str,
    device_ident: Optional[str] = None,
    occurred_at: Optional[datetime] = None,
) -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    raw_dict: Dict[str, Any] = dict(raw_item) if isinstance(raw_item, dict) else {"raw": str(raw_item)}
    resolved_ident = (device_ident or _extract_device_identifier(raw_item)).strip() or "UNKNOWN"
    resolved_cid = await _resolve_and_bind_company(
        db,
        request,
        raw_item,
        device_ident=None if resolved_ident == "UNKNOWN" else resolved_ident,
    )
    occ_dt = occurred_at or to_utc(
        raw_dict.get("occurred_at") or raw_dict.get("timestamp") or raw_dict.get("fixTime") or raw_dict.get("deviceTime")
    )
    ext_key = compute_external_event_key(
        company_id=resolved_cid,
        device_id=resolved_ident,
        packet_type=packet_type,
        occurred_at=occ_dt,
        raw_payload=raw_dict,
    )
    dlq_id = await TelemetryIngestionService.quarantine_packet(
        db,
        company_id=resolved_cid,
        device_id=resolved_ident,
        external_event_key=ext_key,
        raw_payload=raw_dict,
        failure_stage="SCHEMA",
        error_code=error_code,
        error_detail=error_detail,
        occurred_at=occ_dt,
        received_at=now,
        create_dlq_row=True,
    )
    return {
        "status": "quarantined",
        "reason": error_code.lower(),
        "failure_stage": "SCHEMA",
        "error_code": error_code,
        "dlq_id": dlq_id,
        "timestamp": occ_dt,
        "external_event_key": ext_key,
    }


async def _run_watchtower_post_commit(db: AsyncSession, batch_result: Any) -> None:
    try:
        items = (
            batch_result.get("items")
            if isinstance(batch_result, dict)
            else getattr(batch_result, "items", None)
        )
        if not items:
            return
        # Guard: suppress Watchtower on late arrivals (>15m) or replay mode
        vids_by_company: Dict[int, List[int]] = {}
        unresolved_vids: set[int] = set()
        for it in items:
            if (
                isinstance(it, dict)
                and it.get("status") == "accepted"
                and it.get("vehicle_id") is not None
                and not it.get("is_late_arrival")
                and not it.get("replay_mode")
            ):
                vid = int(it["vehicle_id"])
                cid = it.get("company_id")
                if cid is not None:
                    vids_by_company.setdefault(int(cid), [])
                    if vid not in vids_by_company[int(cid)]:
                        vids_by_company[int(cid)].append(vid)
                else:
                    unresolved_vids.add(vid)
        if unresolved_vids:
            rows = (
                await db.execute(select(Vehicle.id, Vehicle.company_id).where(Vehicle.id.in_(unresolved_vids)))
            ).all()
            for vid, cid in rows:
                if cid is not None:
                    vids_by_company.setdefault(int(cid), [])
                    if int(vid) not in vids_by_company[int(cid)]:
                        vids_by_company[int(cid)].append(int(vid))
        if not vids_by_company:
            return
        for cid, company_vids in vids_by_company.items():
            await bind_session_tenant(db, cid)
            wt = WatchtowerService(db=db, company_id=cid)
            for vid in company_vids:
                await wt.evaluate_and_dispatch(
                    rules=["STATIONARY_FUEL_DROP", "UNLOADING_DETENTION"],
                    vehicle_id=vid,
                )
    except Exception as exc:
        logger.debug("Post-commit Watchtower hook skipped: %s", exc)


def verify_telematics_secret(
    request: Request,
    api_key_header: Optional[str] = Security(webhook_header),
) -> bool:
    """
    Validates the hardware provider webhook secret strictly from X-Telematics-Secret header
    using timing-safe constant-time comparison (FG-SEC-032).
    Query-string fallback is explicitly rejected to prevent credential leakage in proxy and server logs.
    """
    active_settings = _get_settings(request)
    expected_secret = getattr(active_settings, "TELEMATICS_WEBHOOK_SECRET", None)
    if not expected_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Telematics ingestion not configured",
        )

    if not api_key_header:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid telematics secret",
        )

    if not hmac.compare_digest(
        api_key_header.encode("utf-8"),
        expected_secret.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid telematics secret",
        )
    return True


@router.post(
    "/webhook",
    response_model=TelematicsBatchResponse,
    dependencies=[Depends(verify_telematics_secret)],
    status_code=status.HTTP_200_OK,
)
async def process_hardware_telematics(
    request: Request,
    raw_body: Any = Body(...),
    db: AsyncSession = Depends(get_db),
):
    """
    Ingest hardware telemetry packets (single object or batch).
    Schema-invalid or physics-failing packets are quarantined to `telemetry_dead_letter_queue`
    and still return HTTP 200 so hardware devices stop retrying poison packets.
    """
    active_settings = _get_settings(request)
    allow_reg = getattr(active_settings, "ALLOW_REGISTRATION_ONLY_TELEMATICS", False)

    raw_items = raw_body if isinstance(raw_body, list) else [raw_body]
    valid_events: List[NormalizedHardwareEvent] = []
    quarantined_items: List[Dict[str, Any]] = []
    header_company_hint = _extract_company_hint(request)
    if header_company_hint is not None:
        await bind_session_tenant(db, header_company_hint)

    for item in raw_items:
        item_company_hint = await _resolve_and_bind_company(db, request, item)
        if not isinstance(item, dict):
            q_res = await TelemetryIngestionService.ingest_single_packet(
                db=db,
                raw_packet=item,
                allow_registration_only=allow_reg,
                expected_company_id=item_company_hint,
                max_age_days=DEFAULT_MAX_AGE_DAYS,
            )
            quarantined_items.append(q_res)
            continue

        normalized_dict = dict(item)
        if "device_id" in normalized_dict and "device_imei" not in normalized_dict:
            normalized_dict["device_imei"] = normalized_dict.get("device_id")
        if "occurred_at" in normalized_dict and "timestamp" not in normalized_dict:
            normalized_dict["timestamp"] = normalized_dict.get("occurred_at")
        if "lat" in normalized_dict and "latitude" not in normalized_dict:
            normalized_dict["latitude"] = normalized_dict.get("lat")
        if "lng" in normalized_dict and "longitude" not in normalized_dict:
            normalized_dict["longitude"] = normalized_dict.get("lng")

        # Carry optional extra fields (`packet_type`, `odometer`, `fuel_level`, `company_id`) in metadata
        meta = dict(normalized_dict.get("source_metadata") or {})
        for extra_k in ("packet_type", "odometer", "odometer_km", "fuel_level", "fuel_liters", "company_id"):
            if normalized_dict.get(extra_k) is not None and extra_k not in meta:
                meta[extra_k] = normalized_dict[extra_k]
        normalized_dict["source_metadata"] = meta

        has_ident = bool(
            str(normalized_dict.get("device_imei") or "").strip()
            or str(normalized_dict.get("vehicle_registration") or "").strip()
        )
        if not has_ident:
            q_res = await TelemetryIngestionService.ingest_single_packet(
                db=db,
                raw_packet=item,
                allow_registration_only=allow_reg,
                expected_company_id=item_company_hint,
                max_age_days=DEFAULT_MAX_AGE_DAYS,
            )
            quarantined_items.append(q_res)
            continue

        try:
            ev = NormalizedHardwareEvent.model_validate(normalized_dict)
            if abs(ev.latitude) > 90.0 or abs(ev.longitude) > 180.0:
                raise ValidationError.from_exception_data("NormalizedHardwareEvent", [])
            valid_events.append(ev)
        except Exception:
            q_res = await TelemetryIngestionService.ingest_single_packet(
                db=db,
                raw_packet=item,
                allow_registration_only=allow_reg,
                expected_company_id=item_company_hint,
                max_age_days=DEFAULT_MAX_AGE_DAYS,
            )
            quarantined_items.append(q_res)

    if valid_events:
        batch_res = await LocationService.process_hardware_batch(
            db=db,
            locations=valid_events,
            allow_registration_only=allow_reg,
            max_age_days=DEFAULT_MAX_AGE_DAYS,
        )
    else:
        batch_res = {
            "accepted": 0,
            "duplicates": 0,
            "rejected": 0,
            "quarantined": 0,
            "items": [],
        }

    result = {
        "accepted": int(batch_res.get("accepted", 0)),
        "duplicates": int(batch_res.get("duplicates", 0)),
        "rejected": int(batch_res.get("rejected", 0)) + len(quarantined_items),
        "quarantined": int(batch_res.get("quarantined", 0)) + len(quarantined_items),
        "items": list(batch_res.get("items") or []) + quarantined_items,
    }

    await db.commit()
    await _run_watchtower_post_commit(db, result)
    return result


@router.post(
    "/traccar",
    response_model=TelematicsBatchResponse,
    dependencies=[Depends(verify_telematics_secret)],
    status_code=status.HTTP_200_OK,
)
async def process_traccar_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Ingest GPS event forwarded by Traccar GPS server.
    Accepts single position JSON, wrapped position JSON, or array of positions.
    """
    body = await request.json()
    items = body if isinstance(body, list) else [body]
    header_company_hint = _extract_company_hint(request)
    if header_company_hint is not None:
        await bind_session_tenant(db, header_company_hint)

    normalized_events: List[NormalizedHardwareEvent] = []
    quarantined_items: List[Dict[str, Any]] = []
    for raw_item in items:
        if not isinstance(raw_item, dict):
            quarantined_items.append(
                await _quarantine_malformed_vendor_item(
                    db,
                    request,
                    raw_item,
                    packet_type="TRACCAR",
                    error_code="INVALID_TRACCAR_PAYLOAD",
                    error_detail="Traccar payload item must be a JSON object.",
                )
            )
            continue
        await _resolve_and_bind_company(db, request, raw_item)
        try:
            event = TraccarService.parse_forward_payload(raw_item)
        except Exception as exc:
            quarantined_items.append(
                await _quarantine_malformed_vendor_item(
                    db,
                    request,
                    raw_item,
                    packet_type="TRACCAR",
                    error_code="TRACCAR_NORMALIZATION_ERROR",
                    error_detail=str(exc),
                )
            )
            continue
        if not event.device_imei:
            quarantined_items.append(
                await _quarantine_malformed_vendor_item(
                    db,
                    request,
                    raw_item,
                    packet_type="TRACCAR",
                    error_code="MISSING_DEVICE_IMEI",
                    error_detail="Traccar payload missing device uniqueId/imei.",
                    occurred_at=event.timestamp,
                )
            )
            continue
        if abs(event.latitude) > 90.0 or abs(event.longitude) > 180.0:
            quarantined_items.append(
                await _quarantine_malformed_vendor_item(
                    db,
                    request,
                    raw_item,
                    packet_type="TRACCAR",
                    error_code="INVALID_COORDINATES",
                    error_detail=f"Coordinates ({event.latitude}, {event.longitude}) out of WGS84 bounds.",
                    device_ident=event.device_imei,
                    occurred_at=event.timestamp,
                )
            )
            continue
        await _resolve_and_bind_company(db, request, raw_item, device_ident=event.device_imei)
        # Convert Traccar km/h speed into canonical m/s before ingestion
        if event.speed is not None and (event.source_metadata or {}).get("speed_unit") == "km/h":
            meta = dict(event.source_metadata or {})
            meta["speed_kmh_raw"] = event.speed
            meta["speed_unit"] = "m/s"
            event = event.model_copy(
                update={"speed": round(float(event.speed) / 3.6, 3), "source_metadata": meta}
            )
        normalized_events.append(event)

    active_settings = _get_settings(request)
    allow_reg = getattr(active_settings, "ALLOW_REGISTRATION_ONLY_TELEMATICS", False)

    if normalized_events:
        batch_res = await LocationService.process_hardware_batch(
            db=db,
            locations=normalized_events,
            allow_registration_only=allow_reg,
            max_age_days=DEFAULT_MAX_AGE_DAYS,
        )
    else:
        batch_res = {"accepted": 0, "duplicates": 0, "rejected": 0, "quarantined": 0, "items": []}

    result = {
        "accepted": int(batch_res.get("accepted", 0)),
        "duplicates": int(batch_res.get("duplicates", 0)),
        "rejected": int(batch_res.get("rejected", 0)) + len(quarantined_items),
        "quarantined": int(batch_res.get("quarantined", 0)) + len(quarantined_items),
        "items": list(batch_res.get("items") or []) + quarantined_items,
    }
    await db.commit()
    await _run_watchtower_post_commit(db, result)
    return result


@router.post(
    "/report",
    response_model=TelematicsBatchResponse,
    dependencies=[Depends(verify_telematics_secret)],
    status_code=status.HTTP_200_OK,
)
async def process_direct_protocol_report(
    request: Request,
    provider: str = Query(
        "generic",
        description="Provider/protocol key: generic, teltonika, queclink, ais140, gt06, tk103, mqtt",
    ),
    db: AsyncSession = Depends(get_db),
):
    """
    Ingests raw vendor payload for specified protocol (GT06, AIS-140, Teltonika, TK103, etc.)
    and normalizes via the Universal GPS Gateway framework.
    """
    body = await request.json()
    items = body if isinstance(body, list) else [body]

    registry = create_default_registry()
    try:
        provider_instance = registry.get_provider(provider)
    except KeyError:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Unsupported provider/protocol '{provider}'",
        )

    header_company_hint = _extract_company_hint(request)
    if header_company_hint is not None:
        await bind_session_tenant(db, header_company_hint)

    normalized_events: List[NormalizedHardwareEvent] = []
    quarantined_items: List[Dict[str, Any]] = []
    for item in items:
        try:
            await _resolve_and_bind_company(db, request, item)
            gps_pos = provider_instance.receive(item)
            if not gps_pos.device_id or abs(gps_pos.latitude) > 90.0 or abs(gps_pos.longitude) > 180.0:
                raise ValueError("Normalized packet missing device_id or out-of-bounds coordinates")
            await _resolve_and_bind_company(db, request, item, device_ident=gps_pos.device_id)
            meta = dict(gps_pos.metadata or {})
            speed_mps = None
            if gps_pos.speed is not None:
                # Gateway providers normalize speed to km/h; store canonical m/s.
                meta["speed_kmh_raw"] = gps_pos.speed
                meta["speed_unit"] = "m/s"
                speed_mps = round(float(gps_pos.speed) / 3.6, 3)
            norm_event = NormalizedHardwareEvent(
                device_imei=gps_pos.device_id,
                latitude=gps_pos.latitude,
                longitude=gps_pos.longitude,
                timestamp=gps_pos.timestamp,
                speed=speed_mps,
                heading=gps_pos.heading,
                accuracy=gps_pos.accuracy,
                ignition_status=gps_pos.ignition,
                source_metadata=meta,
            )
            normalized_events.append(norm_event)
        except Exception as e:
            logger.warning(f"Failed to normalize report for provider {provider}: {e}")
            quarantined_items.append(
                await _quarantine_malformed_vendor_item(
                    db,
                    request,
                    item,
                    packet_type=f"REPORT:{provider}".upper()[:32],
                    error_code="INVALID_PROTOCOL_REPORT",
                    error_detail=f"[{provider}] {e}",
                )
            )

    active_settings = _get_settings(request)
    allow_reg = getattr(active_settings, "ALLOW_REGISTRATION_ONLY_TELEMATICS", False)

    if normalized_events:
        batch_res = await LocationService.process_hardware_batch(
            db=db,
            locations=normalized_events,
            allow_registration_only=allow_reg,
            max_age_days=DEFAULT_MAX_AGE_DAYS,
        )
    else:
        batch_res = {"accepted": 0, "duplicates": 0, "rejected": 0, "quarantined": 0, "items": []}

    result = {
        "accepted": int(batch_res.get("accepted", 0)),
        "duplicates": int(batch_res.get("duplicates", 0)),
        "rejected": int(batch_res.get("rejected", 0)) + len(quarantined_items),
        "quarantined": int(batch_res.get("quarantined", 0)) + len(quarantined_items),
        "items": list(batch_res.get("items") or []) + quarantined_items,
    }
    await db.commit()
    await _run_watchtower_post_commit(db, result)
    return result


# ==============================================================================
# Tenant-Scoped Telematics DLQ & Deterministic Replay Endpoints
# ==============================================================================


@dlq_router.get(
    "/dlq",
    response_model=TelemetryDLQListResponse,
    summary="List Quarantined Telemetry DLQ Items",
)
async def list_telematics_dlq(
    status_filter: Optional[DLQStatus] = Query("QUARANTINED", alias="status"),
    failure_stage: Optional[DLQFailureStage] = Query(None),
    device_id: Optional[str] = Query(None, max_length=128),
    limit: int = Query(100, ge=1, le=500),
    current_user: User = Depends(requires_role(*_TELEMATICS_MANAGER_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_read_uow),
) -> TelemetryDLQListResponse:
    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with a company.",
        )
    svc = TelemetryReplayService(db=uow, company_id=current_user.company_id)
    return await svc.list_dlq_items(
        status_filter=status_filter,
        failure_stage=failure_stage,
        device_id=device_id,
        limit=limit,
    )


@dlq_router.post(
    "/dlq/replay",
    response_model=DLQReplayResponse,
    summary="Deterministically Replay Quarantined DLQ Packets",
)
async def replay_telematics_dlq(
    payload: Optional[DLQReplayRequest] = Body(default=None),
    current_user: User = Depends(requires_role(*_TELEMATICS_MANAGER_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_uow),
) -> DLQReplayResponse:
    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with a company.",
        )
    svc = TelemetryReplayService(db=uow, company_id=current_user.company_id)
    return await svc.replay_dlq(
        device_id=payload.device_id if payload else None,
        limit=payload.limit if payload else 100,
    )


@dlq_router.post(
    "/vehicles/{vehicle_id}/rebuild-projections",
    response_model=RebuildProjectionsResponse,
    summary="Deterministically Rebuild Vehicle Projections from OES",
)
async def rebuild_vehicle_projections(
    vehicle_id: int,
    payload: RebuildProjectionsRequest,
    current_user: User = Depends(requires_role(*_TELEMATICS_MANAGER_ROLES)),
    uow: AbstractUnitOfWork = Depends(get_uow),
) -> RebuildProjectionsResponse:
    if not current_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with a company.",
        )
    svc = TelemetryReplayService(db=uow, company_id=current_user.company_id)
    return await svc.rebuild_vehicle_projections(
        vehicle_id=vehicle_id,
        from_timestamp=payload.from_timestamp,
    )
