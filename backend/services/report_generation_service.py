"""
FleetGuard — Enterprise Report Builder, Archive, Multi-Format Export (PDF/XLSX/CSV) & Scheduler Service
"""

from __future__ import annotations

import base64
import csv
import io
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from xml.sax.saxutils import escape as _xml_escape
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from models.analytics_reports import (
    GeneratedReport,
    ReportDeliveryLog,
    SavedReportConfig,
    ScheduledReport,
)
from models.driver_domain import Driver
from models.expense_domain import Expense
from models.payment_domain import PaymentLifecycleStatus, PaymentTransaction
from models.trip_domain import Trip, TripStatus
from models.user import User
from models.vehicle_domain import Vehicle
from services.analytics_service import (
    _expense_amount,
    _expense_recognized,
    _in_window,
    _trip_ref_dt,
    get_compliance_analytics,
    get_drivers_analytics,
    get_executive_overview,
    get_financial_analytics,
    get_fleet_vehicles_analytics,
    get_fuel_telematics_analytics,
    get_maintenance_analytics,
    get_routes_trips_analytics,
    resolve_date_window,
)
from services.audit_service import record_audit_event, sanitize_csv_cell

logger = logging.getLogger("fleetguard.reports")


# ---------------------------------------------------------------------------
# 12 Canonical Enterprise Report Templates
# ---------------------------------------------------------------------------
REPORT_TEMPLATES: list[dict[str, Any]] = [
    {"code": "EXECUTIVE_BUSINESS", "name": "Executive Business Report", "category": "EXECUTIVE", "description": "Full 18-KPI executive summary, revenue, expense, profit margin, utilization & compliance."},
    {"code": "MONTHLY_FLEET_PERFORMANCE", "name": "Monthly Fleet Performance", "category": "FLEET", "description": "Vehicle utilization, availability, distance travelled, mileage & profit per vehicle."},
    {"code": "VEHICLE_PROFITABILITY", "name": "Vehicle Profitability", "category": "FINANCIAL", "description": "Revenue, recognized expenditure, maintenance cost, net profit & margin by truck."},
    {"code": "DRIVER_PERFORMANCE", "name": "Driver Performance", "category": "DRIVER", "description": "Trips completed, OTD %, fuel efficiency, expense approval rates & leaderboard score."},
    {"code": "FUEL_CONSUMPTION", "name": "Fuel Consumption & Telematics", "category": "FUEL", "description": "Fuel fills, cost, mileage km/L, GPS vs trip distance & purchase discrepancies."},
    {"code": "EXPENSE_LEDGER", "name": "Expense Ledger", "category": "FINANCIAL", "description": "Itemized fleet & trip expenses across statuses, categories & drivers."},
    {"code": "PAYMENT_SETTLEMENT", "name": "Payment Settlement", "category": "FINANCIAL", "description": "Completed settlements, customer receipts, payment methods & reconciliation states."},
    {"code": "TRIP_SUMMARY", "name": "Trip Summary", "category": "OPERATIONS", "description": "Trip-by-trip operational & financial ledger with customer, route, distance & status."},
    {"code": "ROUTE_PROFITABILITY", "name": "Route Profitability", "category": "OPERATIONS", "description": "Corridor frequency, revenue, expense, net profit, deviations & OTD performance."},
    {"code": "MAINTENANCE_COST", "name": "Maintenance Cost", "category": "MAINTENANCE", "description": "Service costs, parts & labour breakdown, downtime hours & breakdowns by vehicle."},
    {"code": "DOCUMENT_COMPLIANCE", "name": "Document Compliance", "category": "COMPLIANCE", "description": "Vehicle & driver regulatory expiry posture, missing documents & verification backlog."},
    {"code": "MONTHLY_PNL", "name": "Monthly Profit & Loss", "category": "FINANCIAL", "description": "Period-by-period realized revenue, recognized operating expenses, net profit & cashflow."},
]

TEMPLATE_MAP = {t["code"]: t for t in REPORT_TEMPLATES}


def _safe_tz(tz_name: Optional[str]) -> timezone | ZoneInfo:
    if not tz_name:
        return ZoneInfo("Asia/Kolkata")
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return timezone.utc


def compute_next_run_at(
    *,
    frequency: str,
    day_of_week: Optional[int] = None,
    day_of_month: Optional[int] = None,
    run_hour: int = 8,
    run_minute: int = 0,
    timezone_name: str = "Asia/Kolkata",
    after_dt: Optional[datetime] = None,
) -> datetime:
    tz = _safe_tz(timezone_name)
    now_utc = after_dt or datetime.now(timezone.utc)
    local_now = now_utc.astimezone(tz)
    freq = (frequency or "WEEKLY").strip().upper()

    candidate = local_now.replace(hour=max(0, min(23, run_hour)), minute=max(0, min(59, run_minute)), second=0, microsecond=0)

    if freq == "DAILY":
        if candidate <= local_now:
            candidate += timedelta(days=1)
    elif freq == "WEEKLY":
        target_wd = day_of_week if day_of_week is not None else 0
        target_wd = max(0, min(6, target_wd))
        days_ahead = (target_wd - local_now.weekday()) % 7
        candidate += timedelta(days=days_ahead)
        if candidate <= local_now:
            candidate += timedelta(days=7)
    elif freq == "MONTHLY":
        dom = max(1, min(28, day_of_month or 1))
        candidate = candidate.replace(day=dom)
        if candidate <= local_now:
            year = candidate.year + (1 if candidate.month == 12 else 0)
            month = 1 if candidate.month == 12 else candidate.month + 1
            candidate = candidate.replace(year=year, month=month, day=dom)
    else:
        if candidate <= local_now:
            candidate += timedelta(days=1)

    return candidate.astimezone(timezone.utc)


def _apply_metrics_sort_limit(
    rows: list[dict[str, Any]],
    columns: list[dict[str, str]],
    *,
    selected_metrics: Optional[list[str]] = None,
    sorting: Optional[dict[str, str]] = None,
) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    if selected_metrics:
        allowed = set(selected_metrics)
        # Keep first identifier column plus selected metric keys
        id_col = columns[:1]
        filtered = [c for c in columns[1:] if c["key"] in allowed]
        if filtered:
            columns = id_col + filtered

    if sorting and sorting.get("field"):
        f_key = sorting["field"]
        desc = (sorting.get("direction") or "desc").lower() == "desc"
        rows = sorted(
            rows,
            key=lambda r: (r.get(f_key) is None, r.get(f_key) if isinstance(r.get(f_key), (int, float)) else str(r.get(f_key) or "")),
            reverse=desc,
        )
    return columns, rows


# ---------------------------------------------------------------------------
# Report Dataset Builder Across All 12 Templates
# ---------------------------------------------------------------------------
async def build_report_dataset(
    db: AsyncSession,
    company_id: int,
    *,
    template_code: str,
    filters: Optional[dict[str, Any]] = None,
    selected_metrics: Optional[list[str]] = None,
    grouping: Optional[str] = None,
    sorting: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    f = filters or {}
    t_code = (template_code or "EXECUTIVE_BUSINESS").strip().upper()
    if t_code not in TEMPLATE_MAP:
        t_code = "EXECUTIVE_BUSINESS"
    meta = TEMPLATE_MAP[t_code]

    period = f.get("period") or "30d"
    start_date = f.get("start_date")
    end_date = f.get("end_date")
    vehicle_id = int(f["vehicle_id"]) if f.get("vehicle_id") not in (None, "", "all") else None
    driver_id = int(f["driver_id"]) if f.get("driver_id") not in (None, "", "all") else None
    trip_status = f.get("trip_status") or None
    customer_name = f.get("customer_name") or None
    grp = grouping or f.get("grouping")
    win = resolve_date_window(period=period, start_date=start_date, end_date=end_date, compare_previous=False)

    columns: list[dict[str, str]] = []
    rows: list[dict[str, Any]] = []
    summary_kpis: dict[str, Any] = {}

    if t_code == "EXECUTIVE_BUSINESS":
        ov = await get_executive_overview(
            db, company_id, period=period, start_date=start_date, end_date=end_date,
            vehicle_id=vehicle_id, driver_id=driver_id, trip_status=trip_status, grouping=grp,
        )
        columns = [
            {"key": "label", "label": "KPI Metric"},
            {"key": "value", "label": "Current Value"},
            {"key": "previous_value", "label": "Previous Period"},
            {"key": "delta_pct", "label": "Change %"},
            {"key": "unit", "label": "Unit"},
            {"key": "formula", "label": "Calculation Formula"},
        ]
        rows = [
            {
                "label": k["label"],
                "value": k["value"] if k["available"] else "Unavailable",
                "previous_value": k["previous_value"] if k["previous_value"] is not None else "—",
                "delta_pct": (
                    f"{k['delta_pct']}%"
                    if k.get("delta_pct") is not None
                    else (f"{k['delta_abs']:+g} vs prev" if k.get("delta_abs") is not None else "—")
                ),
                "unit": k["unit"] or "count",
                "formula": k["formula"],
            }
            for k in ov["kpis"]
        ]
        summary_kpis = {k["code"]: k["value"] for k in ov["kpis"]}

    elif t_code in ("MONTHLY_FLEET_PERFORMANCE", "VEHICLE_PROFITABILITY"):
        fl = await get_fleet_vehicles_analytics(
            db, company_id, period=period, start_date=start_date, end_date=end_date, vehicle_id=vehicle_id
        )
        columns = [
            {"key": "registration_number", "label": "Vehicle"},
            {"key": "status", "label": "Status"},
            {"key": "trips_count", "label": "Trips"},
            {"key": "total_distance_km", "label": "Distance (km)"},
            {"key": "utilization_pct", "label": "Utilization %"},
            {"key": "avg_mileage_kmpl", "label": "Mileage (km/L)"},
            {"key": "revenue", "label": "Revenue (INR)"},
            {"key": "total_expense", "label": "Expense (INR)"},
            {"key": "maintenance_cost", "label": "Maintenance (INR)"},
            {"key": "profit", "label": "Net Profit (INR)"},
            {"key": "compliance_status", "label": "Compliance"},
        ]
        rows = fl["vehicles"]
        summary_kpis = {
            "fleet_size": fl["fleet_size"],
            "total_revenue": round(sum(r["revenue"] for r in rows), 2),
            "total_profit": round(sum(r["profit"] for r in rows), 2),
        }

    elif t_code == "DRIVER_PERFORMANCE":
        dr = await get_drivers_analytics(
            db, company_id, period=period, start_date=start_date, end_date=end_date, driver_id=driver_id
        )
        columns = [
            {"key": "name", "label": "Driver"},
            {"key": "total_trips", "label": "Total Trips"},
            {"key": "completed_trips", "label": "Completed"},
            {"key": "on_time_delivery_pct", "label": "OTD %"},
            {"key": "distance_km", "label": "Distance (km)"},
            {"key": "fuel_efficiency_kmpl", "label": "Fuel Eff (km/L)"},
            {"key": "expense_approval_rate_pct", "label": "Exp Approval %"},
            {"key": "compliance_status", "label": "Compliance"},
            {"key": "performance_score", "label": "Score"},
        ]
        rows = dr["drivers"]
        summary_kpis = {"driver_count": len(rows), "telemetry_available": dr["telemetry_available"]}

    elif t_code == "FUEL_CONSUMPTION":
        fu = await get_fuel_telematics_analytics(
            db, company_id, period=period, start_date=start_date, end_date=end_date, vehicle_id=vehicle_id, grouping=grp
        )
        columns = [
            {"key": "registration_number", "label": "Vehicle"},
            {"key": "purchased_liters", "label": "Fuel Purchased (L)"},
            {"key": "fuel_cost", "label": "Fuel Cost (INR)"},
            {"key": "trip_distance_km", "label": "Trip Distance (km)"},
            {"key": "gps_distance_km", "label": "GPS Distance (km)"},
            {"key": "actual_mileage_kmpl", "label": "Actual Mileage (km/L)"},
            {"key": "gps_derived_mileage_kmpl", "label": "GPS Mileage (km/L)"},
        ]
        rows = fu["by_vehicle"]
        summary_kpis = fu["summary"]

    elif t_code == "EXPENSE_LEDGER":
        exp_q = select(Expense).where(Expense.company_id == company_id)
        if vehicle_id is not None:
            exp_q = exp_q.where(Expense.vehicle_id == vehicle_id)
        if driver_id is not None:
            exp_q = exp_q.where(Expense.driver_id == driver_id)
        exps = list((await db.execute(exp_q.order_by(Expense.created_at.desc()))).scalars().all())
        exps = [e for e in exps if _in_window(e.expense_date or e.created_at, win["start_dt"], win["end_dt"])]
        v_map = {v.id: v.registration_number for v in (await db.execute(select(Vehicle).where(Vehicle.company_id == company_id))).scalars().all()}
        d_map = {d.id: d.name for d in (await db.execute(select(Driver).where(Driver.company_id == company_id))).scalars().all()}

        columns = [
            {"key": "business_id", "label": "Expense ID"},
            {"key": "date", "label": "Date"},
            {"key": "category", "label": "Category"},
            {"key": "vehicle", "label": "Vehicle"},
            {"key": "driver", "label": "Driver"},
            {"key": "amount", "label": "Claimed (INR)"},
            {"key": "recognized_amount", "label": "Approved (INR)"},
            {"key": "status", "label": "Status"},
            {"key": "payment_status", "label": "Payment Status"},
        ]
        rows = [
            {
                "business_id": e.business_id,
                "date": (e.expense_date or e.created_at).strftime("%Y-%m-%d") if (e.expense_date or e.created_at) else "",
                "category": e.category.value,
                "vehicle": v_map.get(e.vehicle_id, "—"),
                "driver": d_map.get(e.driver_id, "—"),
                "amount": round(float(e.amount or 0.0), 2),
                "recognized_amount": round(_expense_amount(e), 2) if _expense_recognized(e) else 0.0,
                "status": e.status.value,
                "payment_status": e.payment_status.value,
            }
            for e in exps
        ]
        summary_kpis = {
            "total_claims": len(rows),
            "recognized_total": round(sum(r["recognized_amount"] for r in rows), 2),
        }

    elif t_code == "PAYMENT_SETTLEMENT":
        pay_q = select(PaymentTransaction).where(PaymentTransaction.company_id == company_id)
        if vehicle_id is not None:
            pay_q = pay_q.where(PaymentTransaction.vehicle_id == vehicle_id)
        if driver_id is not None:
            pay_q = pay_q.where(PaymentTransaction.driver_id == driver_id)
        txs = list((await db.execute(pay_q.order_by(PaymentTransaction.created_at.desc()))).scalars().all())
        txs = [p for p in txs if _in_window(p.transaction_date or p.created_at, win["start_dt"], win["end_dt"])]
        columns = [
            {"key": "business_id", "label": "Transaction ID"},
            {"key": "date", "label": "Date"},
            {"key": "transaction_type", "label": "Type"},
            {"key": "recipient_name", "label": "Recipient"},
            {"key": "payment_method", "label": "Method"},
            {"key": "net_amount", "label": "Net Amount (INR)"},
            {"key": "status", "label": "Status"},
            {"key": "reconciliation_status", "label": "Reconciliation"},
        ]
        rows = [
            {
                "business_id": p.business_id,
                "date": (p.transaction_date or p.created_at).strftime("%Y-%m-%d") if (p.transaction_date or p.created_at) else "",
                "transaction_type": p.transaction_type.value,
                "recipient_name": p.recipient_name,
                "payment_method": p.payment_method.value,
                "net_amount": round(float(p.net_amount or 0.0), 2),
                "status": p.status.value,
                "reconciliation_status": p.reconciliation_status.value,
            }
            for p in txs
        ]
        summary_kpis = {
            "transaction_count": len(rows),
            "completed_volume": round(sum(float(p.net_amount or 0.0) for p in txs if p.status == PaymentLifecycleStatus.COMPLETED), 2),
        }

    elif t_code == "TRIP_SUMMARY":
        fin = await get_financial_analytics(
            db, company_id, period=period, start_date=start_date, end_date=end_date,
            vehicle_id=vehicle_id, driver_id=driver_id, customer_name=customer_name, grouping=grp,
        )
        columns = [
            {"key": "trip_code", "label": "Trip ID"},
            {"key": "route", "label": "Route"},
            {"key": "customer_name", "label": "Customer"},
            {"key": "vehicle", "label": "Vehicle"},
            {"key": "driver", "label": "Driver"},
            {"key": "distance_km", "label": "Distance (km)"},
            {"key": "revenue", "label": "Revenue (INR)"},
            {"key": "expense", "label": "Expense (INR)"},
            {"key": "profit", "label": "Profit (INR)"},
            {"key": "margin_pct", "label": "Margin %"},
        ]
        rows = fin["profitability_analytics"]["by_trip"]
        summary_kpis = {
            "completed_trips": len(rows),
            "gross_revenue": fin["profitability_analytics"]["gross_revenue"],
            "net_profit": fin["profitability_analytics"]["net_operating_profit"],
        }

    elif t_code == "ROUTE_PROFITABILITY":
        rt = await get_routes_trips_analytics(
            db, company_id, period=period, start_date=start_date, end_date=end_date, vehicle_id=vehicle_id, driver_id=driver_id
        )
        columns = [
            {"key": "route", "label": "Route Corridor"},
            {"key": "total_trips", "label": "Trips"},
            {"key": "completed_trips", "label": "Completed"},
            {"key": "avg_distance_km", "label": "Avg Dist (km)"},
            {"key": "on_time_rate_pct", "label": "OTD %"},
            {"key": "revenue", "label": "Revenue (INR)"},
            {"key": "expense", "label": "Expense (INR)"},
            {"key": "profit", "label": "Profit (INR)"},
            {"key": "deviations", "label": "Deviations"},
        ]
        rows = rt["routes"]
        summary_kpis = rt["summary"]

    elif t_code == "MAINTENANCE_COST":
        mt = await get_maintenance_analytics(
            db, company_id, period=period, start_date=start_date, end_date=end_date, vehicle_id=vehicle_id, grouping=grp
        )
        columns = [
            {"key": "registration_number", "label": "Vehicle"},
            {"key": "jobs", "label": "Service Jobs"},
            {"key": "downtime_hours", "label": "Downtime (hrs)"},
            {"key": "total_cost", "label": "Total Cost (INR)"},
        ]
        rows = mt["by_vehicle"]
        summary_kpis = mt["summary"]

    elif t_code == "DOCUMENT_COMPLIANCE":
        cm = await get_compliance_analytics(db, company_id, vehicle_id=vehicle_id, driver_id=driver_id)
        columns = [
            {"key": "entity_type", "label": "Entity Type"},
            {"key": "name", "label": "Vehicle / Driver"},
            {"key": "status", "label": "Compliance Status"},
            {"key": "details", "label": "Details"},
        ]
        rows = [
            {
                "entity_type": "VEHICLE",
                "name": v["registration_number"],
                "status": v["status"],
                "details": f"Expired: {v['expired_count']}, Missing: {v['missing_count']}",
            }
            for v in cm["vehicle_compliance"]
        ] + [
            {
                "entity_type": "DRIVER",
                "name": d["name"],
                "status": d["status"],
                "details": f"Verification: {d['verification_status']}, Lic Expiry: {d['license_valid_until'] or 'Missing'}",
            }
            for d in cm["driver_compliance"]
        ]
        summary_kpis = cm["summary"]

    elif t_code == "MONTHLY_PNL":
        fin = await get_financial_analytics(
            db, company_id, period=period, start_date=start_date, end_date=end_date,
            vehicle_id=vehicle_id, driver_id=driver_id, customer_name=customer_name, grouping=grp,
        )
        columns = [
            {"key": "period", "label": "Period"},
            {"key": "revenue", "label": "Recognized Revenue (INR)"},
            {"key": "expenses", "label": "Recognized Expenses (INR)"},
            {"key": "profit", "label": "Net Operating Profit (INR)"},
        ]
        rows = fin["profitability_analytics"]["monthly_profitability"]
        summary_kpis = {
            "gross_revenue": fin["profitability_analytics"]["gross_revenue"],
            "total_operating_expenses": fin["profitability_analytics"]["total_operating_expenses"],
            "net_operating_profit": fin["profitability_analytics"]["net_operating_profit"],
            "profit_margin_pct": fin["profitability_analytics"]["profit_margin_pct"],
        }

    columns, rows = _apply_metrics_sort_limit(rows, columns, selected_metrics=selected_metrics, sorting=sorting)

    return {
        "template": meta,
        "period_label": win["label"],
        "period_start": win["start_dt"].isoformat() if win["start_dt"] else None,
        "period_end": win["end_dt"].isoformat() if win["end_dt"] else None,
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "summary": summary_kpis,
    }


# ---------------------------------------------------------------------------
# Multi-Format File Rendering (CSV, XLSX, PDF)
# ---------------------------------------------------------------------------
def render_report_csv(dataset: dict[str, Any]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    cols = dataset["columns"]
    w.writerow([sanitize_csv_cell(c["label"]) for c in cols])
    for row in dataset["rows"]:
        w.writerow([sanitize_csv_cell(row.get(c["key"], "")) for c in cols])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def render_report_xlsx(dataset: dict[str, Any], *, company_name: str, generated_by: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws_sum = wb.active
    ws_sum.title = "Executive Summary"

    header_fill = PatternFill("solid", fgColor="087540")
    header_font = Font(bold=True, color="FFFFFF")
    title_font = Font(bold=True, size=14, color="0F172A")

    ws_sum["A1"] = f"THE VAHAN — {dataset['template']['name']}"
    ws_sum["A1"].font = title_font
    ws_sum["A2"] = f"Company: {company_name}"
    ws_sum["A3"] = f"Period: {dataset['period_label']}"
    ws_sum["A4"] = f"Generated By: {generated_by} | Records: {dataset['row_count']}"

    ws_sum["A6"] = "Summary Metric"
    ws_sum["B6"] = "Value"
    ws_sum["A6"].fill = header_fill
    ws_sum["B6"].fill = header_fill
    ws_sum["A6"].font = header_font
    ws_sum["B6"].font = header_font

    r_idx = 7
    for k, v in (dataset.get("summary") or {}).items():
        ws_sum.cell(row=r_idx, column=1, value=sanitize_csv_cell(k.replace("_", " ").title()))
        val_cell = v if isinstance(v, (int, float)) else sanitize_csv_cell(v)
        ws_sum.cell(row=r_idx, column=2, value=val_cell)
        r_idx += 1
    ws_sum.column_dimensions["A"].width = 34
    ws_sum.column_dimensions["B"].width = 24

    ws_data = wb.create_sheet("Report Data")
    cols = dataset["columns"]
    for c_idx, col in enumerate(cols, start=1):
        cell = ws_data.cell(row=1, column=c_idx, value=col["label"])
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="left", vertical="center")
        ws_data.column_dimensions[cell.column_letter].width = max(16, min(36, len(col["label"]) + 6))

    for r_pos, row in enumerate(dataset["rows"], start=2):
        for c_pos, col in enumerate(cols, start=1):
            raw = row.get(col["key"])
            if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                ws_data.cell(row=r_pos, column=c_pos, value=raw)
            else:
                ws_data.cell(row=r_pos, column=c_pos, value=sanitize_csv_cell(raw))

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def render_report_pdf(dataset: dict[str, Any], *, company_name: str, generated_by: str) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"THE VAHAN — {dataset['template']['name']}",
    )
    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("VahanRptTitle", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=15, textColor=colors.HexColor("#0F172A"), spaceAfter=4)
    meta_st = ParagraphStyle("VahanRptMeta", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, textColor=colors.HexColor("#475569"), spaceAfter=3)
    hdr_st = ParagraphStyle("VahanRptHdr", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=7.5, leading=9.5, textColor=colors.white)
    cell_st = ParagraphStyle("VahanRptCell", parent=styles["Normal"], fontName="Helvetica", fontSize=7.5, leading=9.5, textColor=colors.HexColor("#1E293B"))

    def _esc(val: Any) -> str:
        return _xml_escape(str(val if val is not None else "—"))

    summary_line = " | ".join(
        f"{k.replace('_', ' ').title()}: {v}"
        for k, v in list((dataset.get("summary") or {}).items())[:6]
        if v is not None
    ) or "Generated from live database records"

    story: list[Any] = [
        Paragraph(f"THE VAHAN — {_esc(dataset['template']['name'])}", title_st),
        Paragraph(
            f"<b>Company:</b> {_esc(company_name)} &nbsp;|&nbsp; "
            f"<b>Period:</b> {_esc(dataset['period_label'])} &nbsp;|&nbsp; "
            f"<b>Generated By:</b> {_esc(generated_by)} &nbsp;|&nbsp; "
            f"<b>Rows:</b> {dataset['row_count']}",
            meta_st,
        ),
        Paragraph(f"<b>Summary:</b> {_esc(summary_line)}", meta_st),
        Spacer(1, 5 * mm),
    ]

    cols = dataset["columns"][:11]
    if not cols:
        cols = [{"key": "info", "label": "Report Info"}]

    table_data: list[list[Any]] = [[Paragraph(_esc(c["label"]), hdr_st) for c in cols]]
    for r in dataset["rows"][:500]:
        table_data.append([Paragraph(_esc(r.get(c["key"], "—")), cell_st) for c in cols])

    avail_w = 272 * mm
    col_w = [avail_w / len(cols)] * len(cols)
    tbl = Table(table_data, colWidths=col_w, repeatRows=1)
    tbl.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#087540")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ])
    )
    story.append(tbl)
    doc.build(story)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Archive Generation & Persistence
# ---------------------------------------------------------------------------
async def generate_and_archive_report(
    db: AsyncSession,
    *,
    company_id: int,
    company_name: str,
    actor_user: Optional[User],
    template_code: str,
    report_name: Optional[str] = None,
    file_format: str = "PDF",
    filters: Optional[dict[str, Any]] = None,
    selected_metrics: Optional[list[str]] = None,
    grouping: Optional[str] = None,
    sorting: Optional[dict[str, str]] = None,
    config_id: Optional[int] = None,
    schedule_id: Optional[int] = None,
) -> GeneratedReport:
    fmt = (file_format or "PDF").strip().upper()
    if fmt == "EXCEL":
        fmt = "XLSX"
    if fmt not in ("PDF", "XLSX", "CSV"):
        fmt = "PDF"

    t_up = (template_code or "EXECUTIVE_BUSINESS").strip().upper()
    meta = TEMPLATE_MAP.get(t_up, TEMPLATE_MAP["EXECUTIVE_BUSINESS"])
    actor_label = (
        (actor_user.full_name or actor_user.email or actor_user.mobile_number)
        if actor_user
        else "Scheduled Automation"
    )
    uid = f"RPT-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

    dataset = await build_report_dataset(
        db,
        company_id,
        template_code=t_up,
        filters=filters,
        selected_metrics=selected_metrics,
        grouping=grouping,
        sorting=sorting,
    )

    if fmt == "CSV":
        raw_bytes = render_report_csv(dataset)
        ext = "csv"
    elif fmt == "XLSX":
        raw_bytes = render_report_xlsx(dataset, company_name=company_name, generated_by=actor_label)
        ext = "xlsx"
    else:
        raw_bytes = render_report_pdf(dataset, company_name=company_name, generated_by=actor_label)
        ext = "pdf"

    safe_slug = t_up.lower()
    file_name = f"vahan_{safe_slug}_{datetime.now(timezone.utc).strftime('%Y-%m-%d')}_{uid.lower()}.{ext}"
    b64_data = base64.b64encode(raw_bytes).decode("ascii")

    record = GeneratedReport(
        report_uid=uid,
        company_id=company_id,
        config_id=config_id,
        schedule_id=schedule_id,
        report_name=report_name or meta["name"],
        template_code=t_up,
        category=meta["category"],
        generated_by=actor_user.id if actor_user else None,
        generated_by_name=actor_label,
        period_start=dataset.get("period_start"),
        period_end=dataset.get("period_end"),
        filters_json=filters or {},
        file_format=fmt,
        file_name=file_name,
        storage_path=f"reports/{company_id}/{file_name}",
        file_content_b64=b64_data,
        file_size_bytes=len(raw_bytes),
        row_count=dataset["row_count"],
        summary_json=dataset["summary"],
        status="COMPLETED",
    )
    db.add(record)
    await db.flush()

    await record_audit_event(
        db,
        company_id=company_id,
        actor_user=actor_user,
        action="REPORT_GENERATED",
        category="COMPANY_SETTINGS",
        resource_type="REPORT",
        resource_id=str(record.id),
        resource_name=record.report_name,
        new_value={"report_uid": uid, "template_code": t_up, "format": fmt, "row_count": record.row_count},
        emit_ws=False,
    )
    return record


# ---------------------------------------------------------------------------
# Background Scheduled Reports Processor (Duplicate-Safe)
# ---------------------------------------------------------------------------
async def process_due_scheduled_reports(db: AsyncSession) -> int:
    """Execute active scheduled reports whose next_run_at <= now, guarding against duplicates."""
    now = datetime.now(timezone.utc)
    due = list(
        (
            await db.execute(
                select(ScheduledReport).where(
                    ScheduledReport.is_active == True,
                    ScheduledReport.next_run_at.is_not(None),
                    ScheduledReport.next_run_at <= now,
                )
            )
        ).scalars().all()
    )
    executed = 0
    for sched in due:
        win_dt = sched.next_run_at or now
        window_key = f"sched_{sched.id}_{win_dt.astimezone(timezone.utc).strftime('%Y%m%d%H%M')}"
        try:
            delivery = ReportDeliveryLog(
                company_id=sched.company_id,
                schedule_id=sched.id,
                scheduled_window_key=window_key,
                status="PENDING",
                recipients_json=sched.recipients_json or [],
            )
            db.add(delivery)
            await db.flush()
        except IntegrityError:
            await db.rollback()
            continue

        try:
            from models.company import Company
            comp = await db.get(Company, sched.company_id)
            comp_name = comp.company_name if comp else f"Company #{sched.company_id}"

            rpt = await generate_and_archive_report(
                db,
                company_id=sched.company_id,
                company_name=comp_name,
                actor_user=None,
                template_code=sched.template_code,
                report_name=f"[Scheduled] {sched.name}",
                file_format=sched.file_format,
                filters=sched.filters_json or {"period": "30d"},
                schedule_id=sched.id,
            )
            delivery.report_id = rpt.id
            delivery.status = "SUCCESS"
            sched.last_run_at = now
            sched.last_status = "SUCCESS"
            sched.last_error = None
            sched.next_run_at = compute_next_run_at(
                frequency=sched.frequency,
                day_of_week=sched.day_of_week,
                day_of_month=sched.day_of_month,
                run_hour=sched.run_hour,
                run_minute=sched.run_minute,
                timezone_name=sched.timezone_name,
                after_dt=now + timedelta(minutes=1),
            )
            await db.commit()
            executed += 1
        except Exception as err:
            await db.rollback()
            logger.warning("Scheduled report #%s failed: %s", sched.id, err)
            try:
                err_row = await db.get(ScheduledReport, sched.id)
                if err_row:
                    err_row.last_run_at = now
                    err_row.last_status = "FAILED"
                    err_row.last_error = str(err)[:450]
                    err_row.next_run_at = compute_next_run_at(
                        frequency=err_row.frequency,
                        day_of_week=err_row.day_of_week,
                        day_of_month=err_row.day_of_month,
                        run_hour=err_row.run_hour,
                        run_minute=err_row.run_minute,
                        timezone_name=err_row.timezone_name,
                        after_dt=now + timedelta(minutes=1),
                    )
                    await db.commit()
            except Exception:
                await db.rollback()

    return executed
