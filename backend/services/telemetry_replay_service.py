"""
FleetGuard — Deterministic Telemetry Replay & Projection Rebuild Service

Mode A (`replay_dlq`):
  Replays `QUARANTINED` rows from `telemetry_dead_letter_queue` in chronological order
  (`occurred_at ASC NULLS LAST, received_at ASC`) with `replay_mode=True` and zero live
  Watchtower alert storms.

Mode B (`rebuild_vehicle_projections`):
  Deterministically resets `VehicleCurrentLocation` and `FuelState` to the clean state
  prior to `from_timestamp` and folds committed `operational_events` ordered strictly by
  `(occurred_at ASC, id ASC)` without ever mutating `operational_events` rows.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from sqlalchemy import and_, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from database import bind_session_tenant
from models.fuel_domain import FuelSource, FuelState, FuelStateReliability
from models.location_tracking import LocationSource, VehicleCurrentLocation
from models.operational_event import EntityType, EventType, OperationalEvent
from models.telemetry_dlq import TelemetryDeadLetterItem
from models.vehicle_domain import Vehicle
from schemas.telemetry_dlq import (
    DLQReplayItemResult,
    DLQReplayResponse,
    RebuildProjectionsResponse,
    TelemetryDLQItemOut,
    TelemetryDLQListResponse,
)
from services.telemetry_ingestion_service import TelemetryIngestionService, to_utc


def _unwrap_session(db_or_uow: Any) -> AsyncSession:
    session = getattr(db_or_uow, "session", None) or getattr(db_or_uow, "_session", None)
    return session if session is not None else db_or_uow


def _to_dlq_out(row: TelemetryDeadLetterItem) -> TelemetryDLQItemOut:
    return TelemetryDLQItemOut(
        id=str(row.id),
        company_id=row.company_id,
        device_id=row.device_id,
        external_event_key=row.external_event_key,
        raw_payload=dict(row.raw_payload or {}),
        failure_stage=row.failure_stage,
        error_code=row.error_code,
        error_detail=row.error_detail,
        retry_count=int(row.retry_count or 0),
        status=row.status,
        occurred_at=to_utc(row.occurred_at),
        received_at=to_utc(row.received_at) or datetime.now(timezone.utc),
        replayed_at=to_utc(row.replayed_at),
    )


class TelemetryReplayService:
    """Deterministic tenant-scoped DLQ replay and OES projection rebuild engine."""

    def __init__(
        self,
        db: Any,
        company_id: int,
        redis_client: Any = None,
    ) -> None:
        self.uow = db
        self.session: AsyncSession = _unwrap_session(db)
        self.company_id = int(company_id)
        self.redis_client = redis_client

    async def _commit(self) -> None:
        if hasattr(self.uow, "commit"):
            await self.uow.commit()
        else:
            await self.session.commit()

    async def list_dlq_items(
        self,
        *,
        status_filter: Optional[str] = "QUARANTINED",
        failure_stage: Optional[str] = None,
        device_id: Optional[str] = None,
        limit: int = 100,
    ) -> TelemetryDLQListResponse:
        await bind_session_tenant(self.session, self.company_id)
        stmt = (
            select(TelemetryDeadLetterItem)
            .where(TelemetryDeadLetterItem.company_id == self.company_id)
            .order_by(
                TelemetryDeadLetterItem.occurred_at.asc().nulls_last(),
                TelemetryDeadLetterItem.received_at.asc(),
            )
            .limit(min(max(1, int(limit)), 500))
        )
        if status_filter:
            stmt = stmt.where(TelemetryDeadLetterItem.status == status_filter.strip().upper())
        if failure_stage:
            stmt = stmt.where(
                TelemetryDeadLetterItem.failure_stage == failure_stage.strip().upper()
            )
        if device_id:
            stmt = stmt.where(TelemetryDeadLetterItem.device_id == device_id.strip())

        rows = (await self.session.execute(stmt)).scalars().all()
        items = [_to_dlq_out(r) for r in rows]
        return TelemetryDLQListResponse(items=items, total_count=len(items))

    async def replay_dlq(
        self,
        *,
        device_id: Optional[str] = None,
        limit: int = 100,
    ) -> DLQReplayResponse:
        await bind_session_tenant(self.session, self.company_id)
        stmt = (
            select(TelemetryDeadLetterItem)
            .where(
                TelemetryDeadLetterItem.company_id == self.company_id,
                TelemetryDeadLetterItem.status == "QUARANTINED",
            )
            .order_by(
                TelemetryDeadLetterItem.occurred_at.asc().nulls_last(),
                TelemetryDeadLetterItem.received_at.asc(),
            )
            .limit(min(max(1, int(limit)), 500))
        )
        if device_id:
            stmt = stmt.where(TelemetryDeadLetterItem.device_id == device_id.strip())

        rows = (await self.session.execute(stmt)).scalars().all()
        replayed_count = 0
        failed_count = 0
        results: List[DLQReplayItemResult] = []
        now = datetime.now(timezone.utc)

        for item in rows:
            res = await TelemetryIngestionService.ingest_single_packet(
                db=self.session,
                raw_packet=item.raw_payload,
                allow_registration_only=False,
                expected_company_id=self.company_id,
                redis_client=self.redis_client,
                max_age_days=30,
                replay_mode=True,
                create_dlq_row=False,  # Update existing DLQ row in place on continued failure
                require_vehicle_mapping=True,
            )
            outcome_status = res.get("status")
            if outcome_status in ("accepted", "duplicate_ignored", "duplicate"):
                item.status = "REPLAYED"
                item.replayed_at = now
                replayed_count += 1
                results.append(
                    DLQReplayItemResult(
                        dlq_id=str(item.id),
                        device_id=item.device_id,
                        status="REPLAYED",
                    )
                )
            else:
                item.retry_count = int(item.retry_count or 0) + 1
                if res.get("failure_stage"):
                    item.failure_stage = str(res["failure_stage"])[:32]
                if res.get("error_code"):
                    item.error_code = str(res["error_code"])[:64]
                if res.get("reason"):
                    item.error_detail = f"Replay failed: {res['reason']}"[:500]
                failed_count += 1
                results.append(
                    DLQReplayItemResult(
                        dlq_id=str(item.id),
                        device_id=item.device_id,
                        status="QUARANTINED",
                        error_code=item.error_code,
                        error_detail=item.error_detail,
                    )
                )

        await self.session.flush()
        await self._commit()
        return DLQReplayResponse(
            attempted=len(rows),
            replayed_count=replayed_count,
            failed_count=failed_count,
            results=results,
        )

    async def rebuild_vehicle_projections(
        self,
        *,
        vehicle_id: int,
        from_timestamp: datetime,
    ) -> RebuildProjectionsResponse:
        """
        Deterministically resets and folds `VehicleCurrentLocation` and `FuelState`
        for `(company_id, vehicle_id)` from immutable `operational_events` ordered by
        `(occurred_at ASC, id ASC)` without mutating `operational_events`.
        """
        await bind_session_tenant(self.session, self.company_id)
        vehicle = (
            await self.session.execute(
                select(Vehicle).where(
                    Vehicle.id == int(vehicle_id),
                    Vehicle.company_id == self.company_id,
                )
            )
        ).scalar_one_or_none()
        if vehicle is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Vehicle not found.",
            )

        from_ts = to_utc(from_timestamp) or datetime.now(timezone.utc)
        ent_id = str(vehicle.id)

        # Fetch prior events (< from_ts) and replay window events (>= from_ts)
        prior_events = (
            await self.session.execute(
                select(OperationalEvent)
                .where(
                    OperationalEvent.company_id == self.company_id,
                    OperationalEvent.entity_type == EntityType.VEHICLE,
                    OperationalEvent.entity_id == ent_id,
                    OperationalEvent.occurred_at < from_ts,
                )
                .order_by(OperationalEvent.occurred_at.asc(), OperationalEvent.id.asc())
            )
        ).scalars().all()

        replay_events = (
            await self.session.execute(
                select(OperationalEvent)
                .where(
                    OperationalEvent.company_id == self.company_id,
                    OperationalEvent.entity_type == EntityType.VEHICLE,
                    OperationalEvent.entity_id == ent_id,
                    OperationalEvent.occurred_at >= from_ts,
                )
                .order_by(OperationalEvent.occurred_at.asc(), OperationalEvent.id.asc())
            )
        ).scalars().all()

        # Reset VehicleCurrentLocation & FuelState cleanly prior to folding
        await self.session.execute(
            delete(VehicleCurrentLocation).where(
                VehicleCurrentLocation.vehicle_id == vehicle.id
            )
        )
        await self.session.execute(
            delete(FuelState).where(FuelState.vehicle_id == vehicle.id)
        )
        await self.session.flush()

        loc_state: Optional[Dict[str, Any]] = None
        fuel_state: Optional[Dict[str, Any]] = None
        now = datetime.now(timezone.utc)

        def _fold_event(ev: OperationalEvent) -> None:
            nonlocal loc_state, fuel_state
            payload = dict(ev.payload or {})
            ev_ts = to_utc(ev.occurred_at) or now

            # Location projection fold (strictly monotonic by occurred_at)
            lat_raw = payload.get("latitude")
            lng_raw = payload.get("longitude")
            if lat_raw is not None and lng_raw is not None:
                try:
                    lat_f = float(lat_raw)
                    lng_f = float(lng_raw)
                    if loc_state is None or loc_state["last_timestamp"] < ev_ts:
                        loc_state = {
                            "latitude": lat_f,
                            "longitude": lng_f,
                            "speed": float(payload["speed"]) if payload.get("speed") is not None else None,
                            "heading": float(payload["heading"]) if payload.get("heading") is not None else None,
                            "accuracy": float(payload["accuracy"]) if payload.get("accuracy") is not None else None,
                            "last_timestamp": ev_ts,
                            "last_received_at": to_utc(ev.recorded_at) or now,
                        }
                except (TypeError, ValueError):
                    pass

            # Fuel projection fold (strictly monotonic by occurred_at)
            if ev.event_type == EventType.FUEL_FILLED and payload.get("liters") is not None:
                try:
                    liters = float(payload["liters"])
                    prev_lvl = fuel_state["current_level"] if fuel_state is not None else 0.0
                    if fuel_state is None or fuel_state["last_event_at"] < ev_ts:
                        fuel_state = {
                            "current_level": round(prev_lvl + liters, 3),
                            "source": FuelSource.MANUAL,
                            "reliability": FuelStateReliability.HIGH,
                            "last_operational_event_id": str(ev.id),
                            "last_event_at": ev_ts,
                        }
                except (TypeError, ValueError):
                    pass
            elif payload.get("fuel_level") is not None or payload.get("fuel_liters") is not None:
                raw_lvl = payload.get("fuel_level") if payload.get("fuel_level") is not None else payload.get("fuel_liters")
                try:
                    lvl_f = float(raw_lvl)
                    if fuel_state is None or fuel_state["last_event_at"] < ev_ts:
                        fuel_state = {
                            "current_level": lvl_f,
                            "source": FuelSource.SENSOR,
                            "reliability": FuelStateReliability.HIGH,
                            "last_operational_event_id": str(ev.id),
                            "last_event_at": ev_ts,
                        }
                except (TypeError, ValueError):
                    pass

        for ev in prior_events:
            _fold_event(ev)
        for ev in replay_events:
            _fold_event(ev)

        if loc_state is not None:
            self.session.add(
                VehicleCurrentLocation(
                    vehicle_id=vehicle.id,
                    source=LocationSource.HARDWARE_GPS,
                    latitude=loc_state["latitude"],
                    longitude=loc_state["longitude"],
                    speed=loc_state["speed"],
                    heading=loc_state["heading"],
                    accuracy=loc_state["accuracy"],
                    last_timestamp=loc_state["last_timestamp"],
                    last_received_at=loc_state["last_received_at"],
                )
            )

        if fuel_state is not None:
            self.session.add(
                FuelState(
                    vehicle_id=vehicle.id,
                    current_level=fuel_state["current_level"],
                    source=fuel_state["source"],
                    reliability=fuel_state["reliability"],
                    last_operational_event_id=fuel_state["last_operational_event_id"],
                    last_event_at=fuel_state["last_event_at"],
                )
            )

        await self.session.flush()
        await self._commit()

        return RebuildProjectionsResponse(
            vehicle_id=vehicle.id,
            company_id=self.company_id,
            from_timestamp=from_ts,
            events_replayed=len(replay_events),
            current_latitude=loc_state["latitude"] if loc_state else None,
            current_longitude=loc_state["longitude"] if loc_state else None,
            current_fuel_level=fuel_state["current_level"] if fuel_state else None,
            last_location_at=loc_state["last_timestamp"] if loc_state else None,
            last_fuel_event_at=fuel_state["last_event_at"] if fuel_state else None,
        )
