"""
FleetGuard — Universal Telemetry Resolver (Phase 10)
Resolves honest, multi-source telemetry across:
- DIRECT_HARDWARE (OBD-II / CAN-Bus / Telematics GPS wire)
- TRACCAR / GPS_PROVIDER (Cloud telematics protocols)
- DRIVER_APP (Mobile companion GPS stream)
- MANUAL (Admin yard checks & manual coordinate updates)
- NONE (Legacy untracked fleet vehicles)

Strictly prevents false telemetry claims:
- Untracked vehicles never report fake 0 km/h or fake ignition OFF.
- Driver app GPS never claims ignition OFF (no CAN-Bus/ignition sensor on phones).
"""

from datetime import datetime, timezone
from typing import Dict, List, Optional, Any
from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload

from models.vehicle_domain import Vehicle
from models.asset_domain import Asset, AssetType, ConnectionStatus
from models.location_tracking import VehicleCurrentLocation, LocationSource, TelemetrySource, TelemetryStatus
from schemas.vehicle_domain import VehicleResponse


class TelemetryResolver:
    @staticmethod
    def format_time_ago(ts: Optional[datetime], now_utc: datetime) -> str:
        if not ts:
            return "Never"
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        diff_seconds = (now_utc - ts).total_seconds()
        if diff_seconds < 60:
            return "Just now"
        diff_mins = int(diff_seconds / 60)
        if diff_mins < 60:
            return f"{diff_mins}m ago"
        diff_hours = int(diff_mins / 60)
        if diff_hours < 24:
            return f"{diff_hours}h ago"
        diff_days = int(diff_hours / 24)
        return f"{diff_days}d ago"

    @classmethod
    async def resolve_vehicles_telemetry(
        cls,
        db: AsyncSession,
        vehicles: List[Vehicle],
        company_id: int
    ) -> List[VehicleResponse]:
        """
        Enriches a list of vehicles with authoritative, multi-source telemetry data.
        """
        if not vehicles:
            return []

        now_utc = datetime.now(timezone.utc)
        vehicle_ids = [v.id for v in vehicles]

        # 1. Fetch hardware GPS assets assigned to any of these vehicles (no cascading selectins)
        asset_stmt = (
            select(Asset)
            .options(noload("*"))
            .where(
                Asset.company_id == company_id,
                Asset.current_vehicle_id.in_(vehicle_ids),
            )
        )
        asset_res = await db.execute(asset_stmt)
        assets = asset_res.scalars().all()
        asset_map: Dict[int, Asset] = {a.current_vehicle_id: a for a in assets if a.current_vehicle_id is not None}

        # 2. Fetch VehicleCurrentLocation records for these vehicles
        vcl_stmt = (
            select(VehicleCurrentLocation)
            .options(noload("*"))
            .where(VehicleCurrentLocation.vehicle_id.in_(vehicle_ids))
        )
        vcl_res = await db.execute(vcl_stmt)
        vcl_records = vcl_res.scalars().all()

        vcl_map: Dict[int, Dict[str, VehicleCurrentLocation]] = {}
        for r in vcl_records:
            if r.vehicle_id not in vcl_map:
                vcl_map[r.vehicle_id] = {}
            src_key = r.source.value if hasattr(r.source, "value") else str(r.source)
            vcl_map[r.vehicle_id][src_key] = r

        results: List[VehicleResponse] = []

        for v in vehicles:
            v_resp = VehicleResponse.model_validate(v)

            # Determine source, status, speed, ignition, lat, lng, time, message
            telemetry_source = TelemetrySource.NONE.value
            telemetry_status = TelemetryStatus.NO_DEVICE.value
            last_known_lat = None
            last_known_lng = None
            last_known_speed = None
            last_known_ignition = None
            last_telemetry_at = None
            telemetry_message = "Location unavailable: No tracking device installed"
            manual_notes = None

            # PRIORITY 1: Hardware Device Asset
            if v.id in asset_map:
                asset = asset_map[v.id]
                conn_type = str(asset.connection_type or "").upper()
                gps_provider = str(asset.gps_provider or "").upper()

                if "TRACCAR" in gps_provider or "TRACCAR" in conn_type:
                    telemetry_source = TelemetrySource.TRACCAR.value
                elif "PROVIDER" in conn_type:
                    telemetry_source = TelemetrySource.GPS_PROVIDER.value
                else:
                    telemetry_source = TelemetrySource.DIRECT_HARDWARE.value

                last_known_lat = asset.last_known_lat
                last_known_lng = asset.last_known_lng
                last_known_speed = asset.last_known_speed
                last_known_ignition = asset.last_known_ignition

                if asset.last_communication_at:
                    c_ts = asset.last_communication_at
                    if c_ts.tzinfo is None:
                        c_ts = c_ts.replace(tzinfo=timezone.utc)
                    last_telemetry_at = c_ts.isoformat()
                    age_mins = (now_utc - c_ts).total_seconds() / 60.0
                    offline_limit = asset.offline_threshold_minutes or 15

                    if age_mins < -2.0:
                        last_telemetry_at = None
                        telemetry_status = TelemetryStatus.DISCONNECTED.value
                        telemetry_message = "Rejected future telemetry timestamp"
                    elif str(asset.connection_status).upper() in ("DISCONNECTED", "ERROR"):
                        telemetry_status = TelemetryStatus.DISCONNECTED.value
                        telemetry_message = f"Hardware disconnected (last seen {cls.format_time_ago(c_ts, now_utc)})"
                    elif age_mins <= offline_limit:
                        telemetry_status = TelemetryStatus.CONNECTED.value
                        telemetry_message = f"Live GPS tracking active ({cls.format_time_ago(c_ts, now_utc)})"
                    elif age_mins <= 24 * 60:
                        telemetry_status = TelemetryStatus.STALE.value
                        telemetry_message = f"Last location received {cls.format_time_ago(c_ts, now_utc)}"
                    else:
                        telemetry_status = TelemetryStatus.DISCONNECTED.value
                        telemetry_message = f"Hardware offline (last seen {cls.format_time_ago(c_ts, now_utc)})"
                else:
                    telemetry_status = TelemetryStatus.PENDING.value
                    telemetry_message = "Device installed, awaiting first satellite fix"

            # PRIORITY 2: Driver Mobile App Tracking
            elif v.id in vcl_map and any(k in vcl_map[v.id] for k in (LocationSource.PHONE_GPS.value, LocationSource.DRIVER_APP.value)):
                phone_vcl = vcl_map[v.id].get(LocationSource.DRIVER_APP.value) or vcl_map[v.id].get(LocationSource.PHONE_GPS.value)
                telemetry_source = TelemetrySource.DRIVER_APP.value
                last_known_lat = phone_vcl.latitude
                last_known_lng = phone_vcl.longitude
                last_known_speed = phone_vcl.speed
                last_known_ignition = None  # Phone GPS has no CAN/ignition wire

                if phone_vcl.last_timestamp:
                    p_ts = phone_vcl.last_timestamp
                    if p_ts.tzinfo is None:
                        p_ts = p_ts.replace(tzinfo=timezone.utc)
                    last_telemetry_at = p_ts.isoformat()
                    age_mins = (now_utc - p_ts).total_seconds() / 60.0

                    if age_mins < -2.0:
                        last_telemetry_at = None
                        telemetry_status = TelemetryStatus.DISCONNECTED.value
                        telemetry_message = "Rejected future telemetry timestamp"
                    elif age_mins <= 15:
                        telemetry_status = TelemetryStatus.CONNECTED.value
                        telemetry_message = f"Driver App active ({cls.format_time_ago(p_ts, now_utc)})"
                    elif age_mins <= 24 * 60:
                        telemetry_status = TelemetryStatus.STALE.value
                        telemetry_message = f"Driver App signal lost {cls.format_time_ago(p_ts, now_utc)}"
                    else:
                        telemetry_status = TelemetryStatus.DISCONNECTED.value
                        telemetry_message = f"Driver App offline (last seen {cls.format_time_ago(p_ts, now_utc)})"
                else:
                    telemetry_status = TelemetryStatus.STALE.value
                    telemetry_message = "Driver App registered, no recent location"

            # PRIORITY 3: Manual Location Report
            elif v.id in vcl_map and LocationSource.MANUAL.value in vcl_map[v.id]:
                manual_vcl = vcl_map[v.id][LocationSource.MANUAL.value]
                telemetry_source = TelemetrySource.MANUAL.value
                last_known_lat = manual_vcl.latitude
                last_known_lng = manual_vcl.longitude
                last_known_speed = None
                last_known_ignition = None
                meta = manual_vcl.source_metadata or {}
                manual_notes = meta.get("notes") or meta.get("address")

                if manual_vcl.last_timestamp:
                    m_ts = manual_vcl.last_timestamp
                    if m_ts.tzinfo is None:
                        m_ts = m_ts.replace(tzinfo=timezone.utc)
                    last_telemetry_at = m_ts.isoformat()
                    age_hours = (now_utc - m_ts).total_seconds() / 3600.0
                    if age_hours <= 24:
                        telemetry_status = TelemetryStatus.CONNECTED.value
                        telemetry_message = f"Manual location ({cls.format_time_ago(m_ts, now_utc)})"
                    else:
                        telemetry_status = TelemetryStatus.STALE.value
                        telemetry_message = f"Manual location reported {cls.format_time_ago(m_ts, now_utc)}"
                else:
                    telemetry_status = TelemetryStatus.CONNECTED.value
                    telemetry_message = "Manual location recorded"

            # Set resolved telemetry attributes on the Pydantic response
            v_resp.telemetry_source = telemetry_source
            v_resp.telemetry_status = telemetry_status
            v_resp.last_known_lat = last_known_lat
            v_resp.last_known_lng = last_known_lng
            v_resp.last_known_speed = last_known_speed
            v_resp.last_known_ignition = last_known_ignition
            v_resp.last_telemetry_at = last_telemetry_at
            v_resp.telemetry_message = telemetry_message
            v_resp.manual_location_notes = manual_notes

            results.append(v_resp)

        return results
