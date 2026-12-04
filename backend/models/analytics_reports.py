"""
FleetGuard — Enterprise Reports Archive, Saved Configurations, Schedules & Delivery Logs Models
"""

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class SavedReportConfig(Base):
    """Reusable custom report builder configuration saved by a company user."""

    __tablename__ = "saved_report_configs"
    __table_args__ = (
        Index("ix_saved_report_configs_company_cat", "company_id", "category"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    template_code: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(60), nullable=False, default="EXECUTIVE")
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    filters_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    metrics_json: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)
    grouping: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    sorting_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ScheduledReport(Base):
    """Automated recurring report delivery configuration with duplicate-run protection."""

    __tablename__ = "scheduled_reports"
    __table_args__ = (
        Index("ix_scheduled_reports_company_active", "company_id", "is_active", "next_run_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    template_code: Mapped[str] = mapped_column(String(80), nullable=False)
    category: Mapped[str] = mapped_column(String(60), nullable=False, default="EXECUTIVE")
    frequency: Mapped[str] = mapped_column(String(24), nullable=False, default="WEEKLY")  # DAILY | WEEKLY | MONTHLY | CUSTOM
    cron_expression: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    day_of_week: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # 0=Mon..6=Sun
    day_of_month: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # 1..28
    run_hour: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    run_minute: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    timezone_name: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kolkata")
    file_format: Mapped[str] = mapped_column(String(16), nullable=False, default="PDF")  # PDF | XLSX | CSV
    recipients_json: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)
    filters_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    next_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class GeneratedReport(Base):
    """Tenant-scoped Historical Report Archive storing metadata and generated document payload/path."""

    __tablename__ = "generated_reports"
    __table_args__ = (
        Index("ix_generated_reports_company_created", "company_id", "created_at"),
        Index("ix_generated_reports_company_cat", "company_id", "category"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_uid: Mapped[str] = mapped_column(String(40), nullable=False, unique=True, index=True)
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    config_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("saved_report_configs.id", ondelete="SET NULL"), nullable=True
    )
    schedule_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("scheduled_reports.id", ondelete="SET NULL"), nullable=True
    )
    report_name: Mapped[str] = mapped_column(String(220), nullable=False)
    template_code: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(60), nullable=False, default="EXECUTIVE")
    generated_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    generated_by_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    period_start: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    period_end: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    filters_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    file_format: Mapped[str] = mapped_column(String(16), nullable=False, default="PDF")
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    file_content_b64: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="COMPLETED", index=True)
    error_message: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )


class ReportDeliveryLog(Base):
    """Execution & recipient delivery log for scheduled reports with duplicate-window lock."""

    __tablename__ = "report_delivery_logs"
    __table_args__ = (
        UniqueConstraint("schedule_id", "scheduled_window_key", name="uq_report_delivery_window"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    schedule_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("scheduled_reports.id", ondelete="CASCADE"), nullable=False, index=True
    )
    report_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("generated_reports.id", ondelete="SET NULL"), nullable=True
    )
    scheduled_window_key: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="SUCCESS")
    recipients_json: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    delivered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
