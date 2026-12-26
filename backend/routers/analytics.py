"""
FleetGuard — Enterprise Reports & Fleet Intelligence Analytics API Router

Mounted under /api/v1/analytics (strict company_id isolation & server-side RBAC).
"""

import base64
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models.analytics_reports import (
    GeneratedReport,
    ReportDeliveryLog,
    SavedReportConfig,
    ScheduledReport,
)
from models.user import User
from services.analytics_cache import get_analytics_cached, set_analytics_cached
from services.analytics_service import (
    get_compliance_analytics,
    get_drivers_analytics,
    get_executive_overview,
    get_financial_analytics,
    get_fleet_vehicles_analytics,
    get_fuel_telematics_analytics,
    get_maintenance_analytics,
    get_routes_trips_analytics,
)
from services.audit_service import record_audit_event
from services.auth_service import require_any_permission, require_permission
from services.subscription_service import require_feature
from services.report_generation_service import (
    REPORT_TEMPLATES,
    TEMPLATE_MAP,
    build_report_dataset,
    compute_next_run_at,
    generate_and_archive_report,
    render_report_csv,
    render_report_pdf,
    render_report_xlsx,
)

router = APIRouter(prefix="/api/v1/analytics", tags=["Enterprise Analytics & Reports"])


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------
class ReportPreviewRequest(BaseModel):
    template_code: str = Field("EXECUTIVE_BUSINESS")
    filters: dict[str, Any] = Field(default_factory=dict)
    metrics: Optional[list[str]] = None
    grouping: Optional[str] = None
    sorting: Optional[dict[str, str]] = None


class ReportGenerateRequest(BaseModel):
    template_code: str = Field("EXECUTIVE_BUSINESS")
    report_name: Optional[str] = Field(None, max_length=200)
    file_format: str = Field("PDF", description="PDF | XLSX | CSV")
    filters: dict[str, Any] = Field(default_factory=dict)
    metrics: Optional[list[str]] = None
    grouping: Optional[str] = None
    sorting: Optional[dict[str, str]] = None
    config_id: Optional[int] = None


class SavedConfigCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=180)
    template_code: str = Field("EXECUTIVE_BUSINESS")
    category: Optional[str] = None
    description: Optional[str] = Field(None, max_length=1000)
    filters: dict[str, Any] = Field(default_factory=dict)
    metrics: Optional[list[str]] = None
    grouping: Optional[str] = None
    sorting: Optional[dict[str, str]] = None


class ScheduleCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=180)
    template_code: str = Field("EXECUTIVE_BUSINESS")
    frequency: str = Field("WEEKLY", description="DAILY | WEEKLY | MONTHLY | CUSTOM")
    cron_expression: Optional[str] = Field(None, max_length=100)
    day_of_week: Optional[int] = Field(None, ge=0, le=6)
    day_of_month: Optional[int] = Field(None, ge=1, le=28)
    run_hour: int = Field(8, ge=0, le=23)
    run_minute: int = Field(0, ge=0, le=59)
    timezone_name: str = Field("Asia/Kolkata", max_length=64)
    file_format: str = Field("PDF", description="PDF | XLSX | CSV")
    recipients: list[str] = Field(default_factory=list)
    filters: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True


class ScheduleUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=180)
    frequency: Optional[str] = None
    day_of_week: Optional[int] = Field(None, ge=0, le=6)
    day_of_month: Optional[int] = Field(None, ge=1, le=28)
    run_hour: Optional[int] = Field(None, ge=0, le=23)
    run_minute: Optional[int] = Field(None, ge=0, le=59)
    timezone_name: Optional[str] = None
    file_format: Optional[str] = None
    recipients: Optional[list[str]] = None
    filters: Optional[dict[str, Any]] = None
    is_active: Optional[bool] = None


def _media_type(fmt: str) -> str:
    if fmt == "CSV":
        return "text/csv; charset=utf-8"
    if fmt == "XLSX":
        return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return "application/pdf"


# ---------------------------------------------------------------------------
# 1. Domain Analytics Endpoints (Cached & Tenant-Scoped)
# ---------------------------------------------------------------------------
@router.get("/overview")
async def analytics_overview(
    period: Optional[str] = Query("30d"),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    vehicle_id: Optional[int] = Query(None),
    driver_id: Optional[int] = Query(None),
    trip_status: Optional[str] = Query(None),
    grouping: Optional[str] = Query(None),
    compare_previous: bool = Query(True),
    current_user: User = Depends(require_any_permission("reports.view", "dashboard.view")),
    _feature: User = Depends(require_feature("basic_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    ck = f"{period}:{start_date}:{end_date}:{vehicle_id}:{driver_id}:{trip_status}:{grouping}:{compare_previous}"
    cached = await get_analytics_cached(current_user.company_id, "overview", ck)
    if cached is not None:
        return cached
    data = await get_executive_overview(
        db,
        current_user.company_id,
        period=period,
        start_date=start_date,
        end_date=end_date,
        vehicle_id=vehicle_id,
        driver_id=driver_id,
        trip_status=trip_status,
        grouping=grouping,
        compare_previous=compare_previous,
    )
    await set_analytics_cached(current_user.company_id, "overview", ck, data)
    return data


@router.get("/financial")
async def analytics_financial(
    period: Optional[str] = Query("30d"),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    vehicle_id: Optional[int] = Query(None),
    driver_id: Optional[int] = Query(None),
    customer_name: Optional[str] = Query(None),
    grouping: Optional[str] = Query(None),
    compare_previous: bool = Query(True),
    current_user: User = Depends(require_any_permission("payments.view", "expenses.view")),
    _reports_guard: User = Depends(require_permission("reports.view")),
    _feature: User = Depends(require_feature("advanced_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    ck = f"{period}:{start_date}:{end_date}:{vehicle_id}:{driver_id}:{customer_name}:{grouping}:{compare_previous}"
    cached = await get_analytics_cached(current_user.company_id, "financial", ck)
    if cached is not None:
        return cached
    data = await get_financial_analytics(
        db,
        current_user.company_id,
        period=period,
        start_date=start_date,
        end_date=end_date,
        vehicle_id=vehicle_id,
        driver_id=driver_id,
        customer_name=customer_name,
        grouping=grouping,
        compare_previous=compare_previous,
    )
    await set_analytics_cached(current_user.company_id, "financial", ck, data)
    return data


@router.get("/revenue")
async def analytics_revenue(
    period: Optional[str] = Query("30d"),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    vehicle_id: Optional[int] = Query(None),
    driver_id: Optional[int] = Query(None),
    customer_name: Optional[str] = Query(None),
    grouping: Optional[str] = Query(None),
    compare_previous: bool = Query(True),
    current_user: User = Depends(require_any_permission("payments.view", "expenses.view")),
    _reports_guard: User = Depends(require_permission("reports.view")),
    _feature: User = Depends(require_feature("advanced_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    fin = await get_financial_analytics(
        db, current_user.company_id, period=period, start_date=start_date, end_date=end_date,
        vehicle_id=vehicle_id, driver_id=driver_id, customer_name=customer_name,
        grouping=grouping, compare_previous=compare_previous,
    )
    return {"period_label": fin["period_label"], **fin["revenue_analytics"]}


@router.get("/expenses")
async def analytics_expenses(
    period: Optional[str] = Query("30d"),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    vehicle_id: Optional[int] = Query(None),
    driver_id: Optional[int] = Query(None),
    grouping: Optional[str] = Query(None),
    current_user: User = Depends(require_any_permission("expenses.view", "payments.view")),
    _reports_guard: User = Depends(require_permission("reports.view")),
    _feature: User = Depends(require_feature("advanced_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    fin = await get_financial_analytics(
        db, current_user.company_id, period=period, start_date=start_date, end_date=end_date,
        vehicle_id=vehicle_id, driver_id=driver_id, grouping=grouping,
    )
    return {"period_label": fin["period_label"], **fin["expense_analytics"]}


@router.get("/profitability")
async def analytics_profitability(
    period: Optional[str] = Query("30d"),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    vehicle_id: Optional[int] = Query(None),
    driver_id: Optional[int] = Query(None),
    grouping: Optional[str] = Query(None),
    current_user: User = Depends(require_any_permission("payments.view", "expenses.view")),
    _reports_guard: User = Depends(require_permission("reports.view")),
    _feature: User = Depends(require_feature("advanced_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    fin = await get_financial_analytics(
        db, current_user.company_id, period=period, start_date=start_date, end_date=end_date,
        vehicle_id=vehicle_id, driver_id=driver_id, grouping=grouping,
    )
    return {"period_label": fin["period_label"], **fin["profitability_analytics"]}


@router.get("/cashflow")
async def analytics_cashflow(
    period: Optional[str] = Query("30d"),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    vehicle_id: Optional[int] = Query(None),
    driver_id: Optional[int] = Query(None),
    grouping: Optional[str] = Query(None),
    current_user: User = Depends(require_permission("payments.view")),
    _reports_guard: User = Depends(require_permission("reports.view")),
    _feature: User = Depends(require_feature("advanced_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    fin = await get_financial_analytics(
        db, current_user.company_id, period=period, start_date=start_date, end_date=end_date,
        vehicle_id=vehicle_id, driver_id=driver_id, grouping=grouping,
    )
    return {"period_label": fin["period_label"], **fin["cashflow_analytics"]}


@router.get("/fleet")
@router.get("/vehicles")
async def analytics_fleet_vehicles(
    period: Optional[str] = Query("30d"),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    vehicle_id: Optional[int] = Query(None),
    current_user: User = Depends(require_any_permission("reports.view", "vehicles.view", "dashboard.view")),
    _feature: User = Depends(require_feature("basic_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    ck = f"{period}:{start_date}:{end_date}:{vehicle_id}"
    cached = await get_analytics_cached(current_user.company_id, "fleet", ck)
    if cached is not None:
        return cached
    data = await get_fleet_vehicles_analytics(
        db, current_user.company_id, period=period, start_date=start_date, end_date=end_date, vehicle_id=vehicle_id
    )
    await set_analytics_cached(current_user.company_id, "fleet", ck, data)
    return data


@router.get("/drivers")
async def analytics_drivers(
    period: Optional[str] = Query("30d"),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    driver_id: Optional[int] = Query(None),
    w_otd: float = Query(0.35, ge=0, le=1),
    w_completion: float = Query(0.25, ge=0, le=1),
    w_fuel: float = Query(0.20, ge=0, le=1),
    w_safety: float = Query(0.20, ge=0, le=1),
    current_user: User = Depends(require_any_permission("reports.view", "drivers.view")),
    _feature: User = Depends(require_feature("basic_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_drivers_analytics(
        db,
        current_user.company_id,
        period=period,
        start_date=start_date,
        end_date=end_date,
        driver_id=driver_id,
        w_otd=w_otd,
        w_completion=w_completion,
        w_fuel=w_fuel,
        w_safety=w_safety,
    )


@router.get("/fuel")
async def analytics_fuel(
    period: Optional[str] = Query("30d"),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    vehicle_id: Optional[int] = Query(None),
    grouping: Optional[str] = Query(None),
    current_user: User = Depends(require_any_permission("reports.view", "fuel.view")),
    _feature: User = Depends(require_feature("fuel_analytics")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_fuel_telematics_analytics(
        db, current_user.company_id, period=period, start_date=start_date, end_date=end_date,
        vehicle_id=vehicle_id, grouping=grouping,
    )


@router.get("/routes")
@router.get("/trips")
async def analytics_routes_trips(
    period: Optional[str] = Query("30d"),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    vehicle_id: Optional[int] = Query(None),
    driver_id: Optional[int] = Query(None),
    current_user: User = Depends(require_any_permission("reports.view", "trips.view")),
    _feature: User = Depends(require_feature("basic_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_routes_trips_analytics(
        db, current_user.company_id, period=period, start_date=start_date, end_date=end_date,
        vehicle_id=vehicle_id, driver_id=driver_id,
    )


@router.get("/maintenance")
async def analytics_maintenance(
    period: Optional[str] = Query("30d"),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    vehicle_id: Optional[int] = Query(None),
    grouping: Optional[str] = Query(None),
    current_user: User = Depends(require_any_permission("reports.view", "maintenance.view")),
    _feature: User = Depends(require_feature("maintenance_management")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_maintenance_analytics(
        db, current_user.company_id, period=period, start_date=start_date, end_date=end_date,
        vehicle_id=vehicle_id, grouping=grouping,
    )


@router.get("/compliance")
async def analytics_compliance(
    vehicle_id: Optional[int] = Query(None),
    driver_id: Optional[int] = Query(None),
    current_user: User = Depends(require_any_permission("reports.view", "documents.view")),
    _feature: User = Depends(require_feature("advanced_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_compliance_analytics(
        db, current_user.company_id, vehicle_id=vehicle_id, driver_id=driver_id
    )


# ---------------------------------------------------------------------------
# 2. Direct Instant Export (PDF / XLSX / CSV)
# ---------------------------------------------------------------------------
@router.get("/export")
async def export_analytics_instant(
    template_code: str = Query("EXECUTIVE_BUSINESS"),
    file_format: str = Query("PDF"),
    period: Optional[str] = Query("30d"),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    vehicle_id: Optional[int] = Query(None),
    driver_id: Optional[int] = Query(None),
    trip_status: Optional[str] = Query(None),
    grouping: Optional[str] = Query(None),
    archive: bool = Query(True),
    current_user: User = Depends(require_permission("reports.export")),
    _feature: User = Depends(require_feature("advanced_reports")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    fmt = file_format.strip().upper()
    if fmt == "EXCEL":
        fmt = "XLSX"
    if fmt not in ("PDF", "XLSX", "CSV"):
        raise HTTPException(status_code=422, detail="file_format must be PDF, XLSX, or CSV.")

    filters = {
        "period": period,
        "start_date": start_date,
        "end_date": end_date,
        "vehicle_id": vehicle_id,
        "driver_id": driver_id,
        "trip_status": trip_status,
        "grouping": grouping,
    }
    company_name = getattr(getattr(current_user, "company", None), "company_name", None) or f"Company #{current_user.company_id}"

    if archive:
        rec = await generate_and_archive_report(
            db,
            company_id=current_user.company_id,
            company_name=company_name,
            actor_user=current_user,
            template_code=template_code,
            file_format=fmt,
            filters=filters,
            grouping=grouping,
        )
        await db.commit()
        raw_bytes = base64.b64decode(rec.file_content_b64 or "")
        fname = rec.file_name
    else:
        ds = await build_report_dataset(db, current_user.company_id, template_code=template_code, filters=filters, grouping=grouping)
        actor_label = current_user.full_name or current_user.email or f"User #{current_user.id}"
        if fmt == "CSV":
            raw_bytes = render_report_csv(ds)
        elif fmt == "XLSX":
            raw_bytes = render_report_xlsx(ds, company_name=company_name, generated_by=actor_label)
        else:
            raw_bytes = render_report_pdf(ds, company_name=company_name, generated_by=actor_label)
        fname = f"vahan_{template_code.lower()}_{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.{fmt.lower()}"

    return Response(
        content=raw_bytes,
        media_type=_media_type(fmt),
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


# ---------------------------------------------------------------------------
# 3. Report Builder, Templates, Saved Configs & Historical Archive
# ---------------------------------------------------------------------------
@router.get("/reports/templates")
async def list_report_templates(
    current_user: User = Depends(require_permission("reports.view")),
    _feature: User = Depends(require_feature("basic_reports")),
) -> dict[str, Any]:
    return {"templates": REPORT_TEMPLATES}


@router.post("/reports/preview")
async def preview_custom_report(
    payload: ReportPreviewRequest,
    current_user: User = Depends(require_permission("reports.view")),
    _feature: User = Depends(require_feature("advanced_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await build_report_dataset(
        db,
        current_user.company_id,
        template_code=payload.template_code,
        filters=payload.filters,
        selected_metrics=payload.metrics,
        grouping=payload.grouping,
        sorting=payload.sorting,
    )


@router.post("/reports/generate", status_code=status.HTTP_201_CREATED)
async def generate_report_archive_entry(
    payload: ReportGenerateRequest,
    current_user: User = Depends(require_permission("reports.generate")),
    _feature: User = Depends(require_feature("advanced_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    company_name = getattr(getattr(current_user, "company", None), "company_name", None) or f"Company #{current_user.company_id}"
    rec = await generate_and_archive_report(
        db,
        company_id=current_user.company_id,
        company_name=company_name,
        actor_user=current_user,
        template_code=payload.template_code,
        report_name=payload.report_name,
        file_format=payload.file_format,
        filters=payload.filters,
        selected_metrics=payload.metrics,
        grouping=payload.grouping,
        sorting=payload.sorting,
        config_id=payload.config_id,
    )
    await db.commit()
    await db.refresh(rec)
    return {
        "report": _serialize_report(rec),
        "download_url": f"/api/v1/analytics/reports/{rec.id}/download",
    }


@router.get("/reports/configs")
async def list_saved_report_configs(
    current_user: User = Depends(require_permission("reports.view")),
    _feature: User = Depends(require_feature("custom_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rows = (
        await db.execute(
            select(SavedReportConfig)
            .where(SavedReportConfig.company_id == current_user.company_id)
            .order_by(SavedReportConfig.updated_at.desc(), SavedReportConfig.id.desc())
        )
    ).scalars().all()
    return {
        "configs": [
            {
                "id": c.id,
                "name": c.name,
                "template_code": c.template_code,
                "category": c.category,
                "description": c.description,
                "filters": c.filters_json or {},
                "metrics": c.metrics_json or [],
                "grouping": c.grouping,
                "sorting": c.sorting_json,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            }
            for c in rows
        ]
    }


@router.post("/reports/configs", status_code=status.HTTP_201_CREATED)
async def save_report_config(
    payload: SavedConfigCreateRequest,
    current_user: User = Depends(require_permission("reports.generate")),
    _feature: User = Depends(require_feature("custom_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    meta = TEMPLATE_MAP.get(payload.template_code.strip().upper(), TEMPLATE_MAP["EXECUTIVE_BUSINESS"])
    cfg = SavedReportConfig(
        company_id=current_user.company_id,
        name=payload.name.strip(),
        template_code=meta["code"],
        category=(payload.category or meta["category"]).strip().upper(),
        description=payload.description,
        filters_json=payload.filters,
        metrics_json=payload.metrics,
        grouping=payload.grouping,
        sorting_json=payload.sorting,
        created_by=current_user.id,
    )
    db.add(cfg)
    await db.commit()
    await db.refresh(cfg)
    return {"config": {"id": cfg.id, "name": cfg.name, "template_code": cfg.template_code, "category": cfg.category, "filters": cfg.filters_json or {}, "metrics": cfg.metrics_json or [], "grouping": cfg.grouping}}


@router.delete("/reports/configs/{config_id}")
async def delete_saved_report_config(
    config_id: int,
    current_user: User = Depends(require_any_permission("reports.manage", "reports.generate")),
    _feature: User = Depends(require_feature("custom_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cfg = (
        await db.execute(
            select(SavedReportConfig).where(
                SavedReportConfig.id == config_id,
                SavedReportConfig.company_id == current_user.company_id,
            )
        )
    ).scalar_one_or_none()
    if cfg is None:
        raise HTTPException(status_code=404, detail="Saved report configuration not found.")
    await db.delete(cfg)
    await db.commit()
    return {"deleted": True, "id": config_id}


def _serialize_report(r: GeneratedReport) -> dict[str, Any]:
    return {
        "id": r.id,
        "report_uid": r.report_uid,
        "company_id": r.company_id,
        "report_name": r.report_name,
        "template_code": r.template_code,
        "category": r.category,
        "generated_by": r.generated_by,
        "generated_by_name": r.generated_by_name,
        "period_start": r.period_start,
        "period_end": r.period_end,
        "filters": r.filters_json or {},
        "file_format": r.file_format,
        "file_name": r.file_name,
        "storage_path": r.storage_path,
        "file_size_bytes": r.file_size_bytes,
        "row_count": r.row_count,
        "summary": r.summary_json or {},
        "status": r.status,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


@router.get("/reports")
async def list_generated_reports(
    search: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    current_user: User = Depends(require_permission("reports.view")),
    _feature: User = Depends(require_feature("advanced_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    q = select(GeneratedReport).where(GeneratedReport.company_id == current_user.company_id)
    if category:
        q = q.where(GeneratedReport.category == category.strip().upper())
    if search and search.strip():
        term = f"%{search.strip()}%"
        q = q.where(
            or_(
                GeneratedReport.report_name.ilike(term),
                GeneratedReport.report_uid.ilike(term),
                GeneratedReport.template_code.ilike(term),
                GeneratedReport.generated_by_name.ilike(term),
            )
        )
    if date_from:
        try:
            dt_f = datetime.fromisoformat(date_from.replace("Z", "+00:00"))
            if dt_f.tzinfo is None:
                dt_f = dt_f.replace(tzinfo=timezone.utc)
            q = q.where(GeneratedReport.created_at >= dt_f)
        except ValueError:
            pass
    if date_to:
        try:
            dt_t = datetime.fromisoformat(date_to.replace("Z", "+00:00"))
            if dt_t.tzinfo is None:
                dt_t = dt_t.replace(tzinfo=timezone.utc)
            if len(date_to.strip()) <= 10:
                dt_t = dt_t + timedelta(days=1) - timedelta(microseconds=1)
            q = q.where(GeneratedReport.created_at <= dt_t)
        except ValueError:
            pass

    rows = (
        await db.execute(q.order_by(GeneratedReport.created_at.desc(), GeneratedReport.id.desc()).limit(limit))
    ).scalars().all()
    return {"reports": [_serialize_report(r) for r in rows], "total": len(rows)}


@router.get("/reports/{report_id}")
async def get_generated_report_detail(
    report_id: int,
    current_user: User = Depends(require_permission("reports.view")),
    _feature: User = Depends(require_feature("advanced_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rec = (
        await db.execute(
            select(GeneratedReport).where(
                GeneratedReport.id == report_id,
                GeneratedReport.company_id == current_user.company_id,
            )
        )
    ).scalar_one_or_none()
    if rec is None:
        raise HTTPException(status_code=404, detail="Report not found.")
    preview = await build_report_dataset(
        db,
        current_user.company_id,
        template_code=rec.template_code,
        filters=rec.filters_json or {},
    )
    return {"report": _serialize_report(rec), "preview": preview}


@router.get("/reports/{report_id}/download")
async def download_generated_report(
    report_id: int,
    current_user: User = Depends(require_permission("reports.export")),
    _feature: User = Depends(require_feature("advanced_reports")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    rec = (
        await db.execute(
            select(GeneratedReport).where(
                GeneratedReport.id == report_id,
                GeneratedReport.company_id == current_user.company_id,
            )
        )
    ).scalar_one_or_none()
    if rec is None:
        raise HTTPException(status_code=404, detail="Archived report not found.")

    if rec.file_content_b64:
        raw_bytes = base64.b64decode(rec.file_content_b64)
    else:
        ds = await build_report_dataset(db, current_user.company_id, template_code=rec.template_code, filters=rec.filters_json or {})
        company_name = getattr(getattr(current_user, "company", None), "company_name", None) or f"Company #{current_user.company_id}"
        actor_label = rec.generated_by_name or "System"
        if rec.file_format == "CSV":
            raw_bytes = render_report_csv(ds)
        elif rec.file_format == "XLSX":
            raw_bytes = render_report_xlsx(ds, company_name=company_name, generated_by=actor_label)
        else:
            raw_bytes = render_report_pdf(ds, company_name=company_name, generated_by=actor_label)

    return Response(
        content=raw_bytes,
        media_type=_media_type(rec.file_format),
        headers={"Content-Disposition": f'attachment; filename="{rec.file_name}"'},
    )


@router.post("/reports/{report_id}/regenerate", status_code=status.HTTP_201_CREATED)
async def regenerate_archived_report(
    report_id: int,
    current_user: User = Depends(require_permission("reports.generate")),
    _feature: User = Depends(require_feature("advanced_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    prev = (
        await db.execute(
            select(GeneratedReport).where(
                GeneratedReport.id == report_id,
                GeneratedReport.company_id == current_user.company_id,
            )
        )
    ).scalar_one_or_none()
    if prev is None:
        raise HTTPException(status_code=404, detail="Report not found.")
    company_name = getattr(getattr(current_user, "company", None), "company_name", None) or f"Company #{current_user.company_id}"
    rec = await generate_and_archive_report(
        db,
        company_id=current_user.company_id,
        company_name=company_name,
        actor_user=current_user,
        template_code=prev.template_code,
        report_name=prev.report_name,
        file_format=prev.file_format,
        filters=prev.filters_json or {},
        config_id=prev.config_id,
    )
    await db.commit()
    await db.refresh(rec)
    return {"report": _serialize_report(rec)}


@router.delete("/reports/{report_id}")
async def delete_archived_report(
    report_id: int,
    current_user: User = Depends(require_permission("reports.manage")),
    _feature: User = Depends(require_feature("advanced_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rec = (
        await db.execute(
            select(GeneratedReport).where(
                GeneratedReport.id == report_id,
                GeneratedReport.company_id == current_user.company_id,
            )
        )
    ).scalar_one_or_none()
    if rec is None:
        raise HTTPException(status_code=404, detail="Archived report not found.")
    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="REPORT_DELETED",
        category="COMPANY_SETTINGS",
        resource_type="REPORT",
        resource_id=str(rec.id),
        resource_name=rec.report_name,
    )
    await db.delete(rec)
    await db.commit()
    return {"deleted": True, "id": report_id}


# ---------------------------------------------------------------------------
# 4. Scheduled Reporting & Delivery Logs
# ---------------------------------------------------------------------------
def _serialize_schedule(s: ScheduledReport) -> dict[str, Any]:
    return {
        "id": s.id,
        "company_id": s.company_id,
        "name": s.name,
        "template_code": s.template_code,
        "category": s.category,
        "frequency": s.frequency,
        "cron_expression": s.cron_expression,
        "day_of_week": s.day_of_week,
        "day_of_month": s.day_of_month,
        "run_hour": s.run_hour,
        "run_minute": s.run_minute,
        "timezone_name": s.timezone_name,
        "file_format": s.file_format,
        "recipients": s.recipients_json or [],
        "filters": s.filters_json or {},
        "is_active": s.is_active,
        "next_run_at": s.next_run_at.isoformat() if s.next_run_at else None,
        "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
        "last_status": s.last_status,
        "last_error": s.last_error,
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }


@router.get("/schedules")
async def list_scheduled_reports(
    current_user: User = Depends(require_permission("reports.view")),
    _feature: User = Depends(require_feature("custom_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rows = (
        await db.execute(
            select(ScheduledReport)
            .where(ScheduledReport.company_id == current_user.company_id)
            .order_by(ScheduledReport.created_at.desc())
        )
    ).scalars().all()
    logs = (
        await db.execute(
            select(ReportDeliveryLog)
            .where(ReportDeliveryLog.company_id == current_user.company_id)
            .order_by(ReportDeliveryLog.delivered_at.desc())
            .limit(40)
        )
    ).scalars().all()
    return {
        "schedules": [_serialize_schedule(s) for s in rows],
        "delivery_logs": [
            {
                "id": l.id,
                "schedule_id": l.schedule_id,
                "report_id": l.report_id,
                "scheduled_window_key": l.scheduled_window_key,
                "status": l.status,
                "recipients": l.recipients_json or [],
                "error_message": l.error_message,
                "delivered_at": l.delivered_at.isoformat() if l.delivered_at else None,
            }
            for l in logs
        ],
    }


@router.post("/schedules", status_code=status.HTTP_201_CREATED)
async def create_scheduled_report(
    payload: ScheduleCreateRequest,
    current_user: User = Depends(require_permission("reports.schedule")),
    _feature: User = Depends(require_feature("custom_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    freq = payload.frequency.strip().upper()
    if freq not in ("DAILY", "WEEKLY", "MONTHLY", "CUSTOM"):
        raise HTTPException(status_code=422, detail="frequency must be DAILY, WEEKLY, MONTHLY, or CUSTOM.")
    fmt = payload.file_format.strip().upper()
    if fmt == "EXCEL":
        fmt = "XLSX"
    if fmt not in ("PDF", "XLSX", "CSV"):
        raise HTTPException(status_code=422, detail="file_format must be PDF, XLSX, or CSV.")

    meta = TEMPLATE_MAP.get(payload.template_code.strip().upper(), TEMPLATE_MAP["EXECUTIVE_BUSINESS"])
    next_run = compute_next_run_at(
        frequency=freq,
        day_of_week=payload.day_of_week,
        day_of_month=payload.day_of_month,
        run_hour=payload.run_hour,
        run_minute=payload.run_minute,
        timezone_name=payload.timezone_name,
    )
    sched = ScheduledReport(
        company_id=current_user.company_id,
        name=payload.name.strip(),
        template_code=meta["code"],
        category=meta["category"],
        frequency=freq,
        cron_expression=payload.cron_expression,
        day_of_week=payload.day_of_week,
        day_of_month=payload.day_of_month,
        run_hour=payload.run_hour,
        run_minute=payload.run_minute,
        timezone_name=payload.timezone_name,
        file_format=fmt,
        recipients_json=[r.strip() for r in payload.recipients if r.strip()],
        filters_json=payload.filters or {"period": "30d"},
        is_active=payload.is_active,
        next_run_at=next_run,
        created_by=current_user.id,
    )
    db.add(sched)
    await db.flush()
    await record_audit_event(
        db,
        company_id=current_user.company_id,
        actor_user=current_user,
        action="REPORT_SCHEDULE_CREATED",
        category="COMPANY_SETTINGS",
        resource_type="REPORT_SCHEDULE",
        resource_id=str(sched.id),
        resource_name=sched.name,
        new_value={"frequency": freq, "format": fmt, "recipients_count": len(sched.recipients_json or [])},
    )
    await db.commit()
    await db.refresh(sched)
    return {"schedule": _serialize_schedule(sched)}


@router.patch("/schedules/{schedule_id}")
async def update_scheduled_report(
    schedule_id: int,
    payload: ScheduleUpdateRequest,
    current_user: User = Depends(require_permission("reports.schedule")),
    _feature: User = Depends(require_feature("custom_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sched = (
        await db.execute(
            select(ScheduledReport).where(
                ScheduledReport.id == schedule_id,
                ScheduledReport.company_id == current_user.company_id,
            )
        )
    ).scalar_one_or_none()
    if sched is None:
        raise HTTPException(status_code=404, detail="Scheduled report not found.")

    data = payload.model_dump(exclude_unset=True)
    if "file_format" in data and data["file_format"]:
        fmt = data["file_format"].strip().upper()
        data["file_format"] = "XLSX" if fmt == "EXCEL" else fmt
    if "recipients" in data:
        sched.recipients_json = [r.strip() for r in (data.pop("recipients") or []) if r.strip()]
    if "filters" in data:
        sched.filters_json = data.pop("filters") or {}
    for k, v in data.items():
        setattr(sched, k, v)

    sched.next_run_at = compute_next_run_at(
        frequency=sched.frequency,
        day_of_week=sched.day_of_week,
        day_of_month=sched.day_of_month,
        run_hour=sched.run_hour,
        run_minute=sched.run_minute,
        timezone_name=sched.timezone_name,
    )
    await db.commit()
    await db.refresh(sched)
    return {"schedule": _serialize_schedule(sched)}


@router.post("/schedules/{schedule_id}/run-now")
async def run_scheduled_report_now(
    schedule_id: int,
    current_user: User = Depends(require_permission("reports.schedule")),
    _feature: User = Depends(require_feature("custom_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sched = (
        await db.execute(
            select(ScheduledReport).where(
                ScheduledReport.id == schedule_id,
                ScheduledReport.company_id == current_user.company_id,
            )
        )
    ).scalar_one_or_none()
    if sched is None:
        raise HTTPException(status_code=404, detail="Scheduled report not found.")

    company_name = getattr(getattr(current_user, "company", None), "company_name", None) or f"Company #{current_user.company_id}"
    now = datetime.now(timezone.utc)
    rpt = await generate_and_archive_report(
        db,
        company_id=current_user.company_id,
        company_name=company_name,
        actor_user=current_user,
        template_code=sched.template_code,
        report_name=f"[Scheduled] {sched.name}",
        file_format=sched.file_format,
        filters=sched.filters_json or {"period": "30d"},
        schedule_id=sched.id,
    )
    window_key = f"manual_{sched.id}_{now.strftime('%Y%m%d%H%M%S%f')}"
    log = ReportDeliveryLog(
        company_id=current_user.company_id,
        schedule_id=sched.id,
        report_id=rpt.id,
        scheduled_window_key=window_key[:79],
        status="SUCCESS",
        recipients_json=sched.recipients_json or [],
    )
    db.add(log)
    sched.last_run_at = now
    sched.last_status = "SUCCESS"
    await db.commit()
    await db.refresh(rpt)
    return {"report": _serialize_report(rpt), "delivery_status": "SUCCESS"}


@router.delete("/schedules/{schedule_id}")
async def delete_scheduled_report(
    schedule_id: int,
    current_user: User = Depends(require_permission("reports.schedule")),
    _feature: User = Depends(require_feature("custom_reports")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sched = (
        await db.execute(
            select(ScheduledReport).where(
                ScheduledReport.id == schedule_id,
                ScheduledReport.company_id == current_user.company_id,
            )
        )
    ).scalar_one_or_none()
    if sched is None:
        raise HTTPException(status_code=404, detail="Scheduled report not found.")
    await db.delete(sched)
    await db.commit()
    return {"deleted": True, "id": schedule_id}
