"""
FleetGuard — Google Sheets Subscription Request Sync Service

Synchronizes incoming subscription requests and Super Admin request status updates
to a dedicated Google Spreadsheet using the Google Sheets API v4 and backend
service-account credentials.

Security & Reliability:
  - Credentials remain strictly on the backend (environment variable JSON or server file).
  - Database persistence always commits first; temporary Google Sheets outages never fail
    customer request submissions or Super Admin actions.
  - Idempotent upsert avoids duplicate rows on retries by tracking `google_sheet_row_number`
    and falling back to column A lookup (`Request ID`).
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

import httpx

from config import settings
from models.subscription_domain import GoogleSheetSyncStatus, SubscriptionRequest

logger = logging.getLogger("fleetguard.google_sheets")

SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"
SHEETS_API_BASE = "https://sheets.googleapis.com/v4/spreadsheets"

SHEET_HEADERS: list[str] = [
    "Request ID",
    "Submission Date",
    "Company Name",
    "Contact Person",
    "Email",
    "Phone Number",
    "City",
    "State",
    "Country",
    "Selected Plan",
    "Price Per Truck",
    "Requested Vehicle Quantity",
    "Estimated Monthly Amount",
    "Request Status",
    "Created Company ID",
    "Admin Notes",
]


def is_google_sheets_configured() -> bool:
    if not getattr(settings, "GOOGLE_SHEETS_ENABLED", False):
        return False
    spreadsheet_id = (getattr(settings, "GOOGLE_SHEETS_SPREADSHEET_ID", None) or "").strip()
    if not spreadsheet_id:
        return False
    raw_json = (getattr(settings, "GOOGLE_SHEETS_SERVICE_ACCOUNT_JSON", None) or "").strip()
    file_path = (getattr(settings, "GOOGLE_SHEETS_SERVICE_ACCOUNT_FILE", None) or "").strip()
    return bool(raw_json or (file_path and Path(file_path).is_file()))


def _load_service_account_info() -> dict[str, Any]:
    raw_json = (getattr(settings, "GOOGLE_SHEETS_SERVICE_ACCOUNT_JSON", None) or "").strip()
    if raw_json:
        return json.loads(raw_json)
    file_path = (getattr(settings, "GOOGLE_SHEETS_SERVICE_ACCOUNT_FILE", None) or "").strip()
    if file_path and Path(file_path).is_file():
        return json.loads(Path(file_path).read_text(encoding="utf-8"))
    raise RuntimeError("Google Sheets service account credentials are not configured.")


def _mint_access_token_sync() -> str:
    from google.auth.transport.requests import Request as GoogleAuthRequest
    from google.oauth2 import service_account

    info = _load_service_account_info()
    creds = service_account.Credentials.from_service_account_info(info, scopes=[SHEETS_SCOPE])
    creds.refresh(GoogleAuthRequest())
    if not creds.token:
        raise RuntimeError("Failed to obtain Google OAuth2 access token for Sheets API.")
    return str(creds.token)


async def _get_access_token() -> str:
    return await asyncio.to_thread(_mint_access_token_sync)


def format_request_sheet_row(req: SubscriptionRequest) -> list[Any]:
    submitted_str = (
        req.created_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        if req.created_at
        else datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    )
    return [
        req.request_id,
        submitted_str,
        req.company_name,
        req.contact_person_name,
        req.email,
        req.phone_number,
        req.city,
        req.state,
        req.country,
        req.plan_code,
        float(req.price_per_truck),
        int(req.requested_vehicle_quantity),
        float(req.estimated_monthly_amount),
        req.request_status,
        str(req.created_company_id) if req.created_company_id is not None else "",
        req.admin_notes or "",
    ]


def _extract_row_from_updated_range(updated_range: str) -> Optional[int]:
    # e.g. "'Subscription Requests'!A12:P12" -> 12
    if not updated_range or "!" not in updated_range:
        return None
    cell_part = updated_range.split("!", 1)[1].split(":", 1)[0]
    digits = "".join(ch for ch in cell_part if ch.isdigit())
    return int(digits) if digits else None


async def _ensure_headers(
    client: httpx.AsyncClient,
    headers_http: dict[str, str],
    spreadsheet_id: str,
    sheet_name: str,
) -> None:
    range_ref = quote(f"'{sheet_name}'!A1:P1", safe="!:'")
    resp = await client.get(f"{SHEETS_API_BASE}/{spreadsheet_id}/values/{range_ref}", headers=headers_http)
    if resp.status_code == 200:
        existing = resp.json().get("values") or []
        if existing and existing[0] == SHEET_HEADERS:
            return
    put_resp = await client.put(
        f"{SHEETS_API_BASE}/{spreadsheet_id}/values/{range_ref}",
        params={"valueInputOption": "RAW"},
        headers=headers_http,
        json={"values": [SHEET_HEADERS]},
    )
    put_resp.raise_for_status()


async def _find_existing_row_number(
    client: httpx.AsyncClient,
    headers_http: dict[str, str],
    spreadsheet_id: str,
    sheet_name: str,
    request_id: str,
) -> Optional[int]:
    range_ref = quote(f"'{sheet_name}'!A:A", safe="!:'")
    resp = await client.get(f"{SHEETS_API_BASE}/{spreadsheet_id}/values/{range_ref}", headers=headers_http)
    if resp.status_code != 200:
        return None
    values = resp.json().get("values") or []
    for idx, row in enumerate(values, start=1):
        if row and str(row[0]).strip() == request_id:
            return idx
    return None


async def sync_subscription_request_to_sheet(
    req: SubscriptionRequest,
    *,
    max_attempts: int = 2,
) -> tuple[str, Optional[int], Optional[str]]:
    """
    Push or update a single SubscriptionRequest row in Google Sheets.
    Returns (sync_status, row_number, error_message) and never raises.
    """
    if not is_google_sheets_configured():
        req.google_sheet_sync_status = GoogleSheetSyncStatus.DISABLED.value
        req.google_sheet_last_error = (
            "Google Sheets sync disabled or spreadsheet/service-account credentials not configured."
        )
        return req.google_sheet_sync_status, req.google_sheet_row_number, req.google_sheet_last_error

    spreadsheet_id = settings.GOOGLE_SHEETS_SPREADSHEET_ID.strip()
    sheet_name = (settings.GOOGLE_SHEETS_WORKSHEET_NAME or "Subscription Requests").strip()
    row_values = format_request_sheet_row(req)

    last_err: Optional[str] = None
    for attempt in range(1, max_attempts + 1):
        req.google_sheet_sync_attempts = (req.google_sheet_sync_attempts or 0) + 1
        try:
            token = await _get_access_token()
            http_headers = {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            }
            async with httpx.AsyncClient(timeout=10.0) as client:
                await _ensure_headers(client, http_headers, spreadsheet_id, sheet_name)

                target_row = req.google_sheet_row_number
                if not target_row:
                    target_row = await _find_existing_row_number(
                        client, http_headers, spreadsheet_id, sheet_name, req.request_id
                    )

                if target_row:
                    update_ref = quote(f"'{sheet_name}'!A{target_row}:P{target_row}", safe="!:'")
                    resp = await client.put(
                        f"{SHEETS_API_BASE}/{spreadsheet_id}/values/{update_ref}",
                        params={"valueInputOption": "USER_ENTERED"},
                        headers=http_headers,
                        json={"values": [row_values]},
                    )
                    resp.raise_for_status()
                else:
                    append_ref = quote(f"'{sheet_name}'!A:P", safe="!:'")
                    resp = await client.post(
                        f"{SHEETS_API_BASE}/{spreadsheet_id}/values/{append_ref}:append",
                        params={
                            "valueInputOption": "USER_ENTERED",
                            "insertDataOption": "INSERT_ROWS",
                        },
                        headers=http_headers,
                        json={"values": [row_values]},
                    )
                    resp.raise_for_status()
                    updated_range = (resp.json().get("updates") or {}).get("updatedRange", "")
                    target_row = _extract_row_from_updated_range(updated_range)

                req.google_sheet_row_number = target_row
                req.google_sheet_sync_status = GoogleSheetSyncStatus.SYNCED.value
                req.google_sheet_last_error = None
                req.google_sheet_last_synced_at = datetime.now(timezone.utc)
                return req.google_sheet_sync_status, target_row, None

        except Exception as exc:
            last_err = f"{type(exc).__name__}: {str(exc)[:400]}"
            logger.warning(
                "Google Sheets sync failed for request_id=%s attempt=%s/%s: %s",
                req.request_id,
                attempt,
                max_attempts,
                last_err,
            )
            if attempt < max_attempts:
                await asyncio.sleep(0.5 * attempt)

    req.google_sheet_sync_status = GoogleSheetSyncStatus.FAILED.value
    req.google_sheet_last_error = last_err
    return req.google_sheet_sync_status, req.google_sheet_row_number, last_err
