"""Add enterprise reporting configs, archive, schedules, delivery logs, and analytics performance indexes.

Revision ID: i3c4d5e6f7a8
Revises: h2b3c4d5e6f7
Create Date: 2026-12-03 18:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "i3c4d5e6f7a8"
down_revision: Union[str, None] = "h2b3c4d5e6f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = set(inspector.get_table_names())

    if "saved_report_configs" not in existing_tables:
        op.create_table(
            "saved_report_configs",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(length=200), nullable=False),
            sa.Column("template_code", sa.String(length=80), nullable=False),
            sa.Column("category", sa.String(length=60), nullable=False, server_default="EXECUTIVE"),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("filters_json", sa.JSON(), nullable=True),
            sa.Column("metrics_json", sa.JSON(), nullable=True),
            sa.Column("grouping", sa.String(length=60), nullable=True),
            sa.Column("sorting_json", sa.JSON(), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_saved_report_configs_company_id", "saved_report_configs", ["company_id"])
        op.create_index("ix_saved_report_configs_company_cat", "saved_report_configs", ["company_id", "category"])

    if "scheduled_reports" not in existing_tables:
        op.create_table(
            "scheduled_reports",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(length=200), nullable=False),
            sa.Column("template_code", sa.String(length=80), nullable=False),
            sa.Column("category", sa.String(length=60), nullable=False, server_default="EXECUTIVE"),
            sa.Column("frequency", sa.String(length=24), nullable=False, server_default="WEEKLY"),
            sa.Column("cron_expression", sa.String(length=100), nullable=True),
            sa.Column("day_of_week", sa.Integer(), nullable=True),
            sa.Column("day_of_month", sa.Integer(), nullable=True),
            sa.Column("run_hour", sa.Integer(), nullable=False, server_default="8"),
            sa.Column("run_minute", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("timezone_name", sa.String(length=64), nullable=False, server_default="Asia/Kolkata"),
            sa.Column("file_format", sa.String(length=16), nullable=False, server_default="PDF"),
            sa.Column("recipients_json", sa.JSON(), nullable=True),
            sa.Column("filters_json", sa.JSON(), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_status", sa.String(length=30), nullable=True),
            sa.Column("last_error", sa.String(length=500), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_scheduled_reports_company_id", "scheduled_reports", ["company_id"])
        op.create_index("ix_scheduled_reports_company_active", "scheduled_reports", ["company_id", "is_active", "next_run_at"])

    if "generated_reports" not in existing_tables:
        op.create_table(
            "generated_reports",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("report_uid", sa.String(length=40), nullable=False, unique=True),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("config_id", sa.Integer(), sa.ForeignKey("saved_report_configs.id", ondelete="SET NULL"), nullable=True),
            sa.Column("schedule_id", sa.Integer(), sa.ForeignKey("scheduled_reports.id", ondelete="SET NULL"), nullable=True),
            sa.Column("report_name", sa.String(length=220), nullable=False),
            sa.Column("template_code", sa.String(length=80), nullable=False),
            sa.Column("category", sa.String(length=60), nullable=False, server_default="EXECUTIVE"),
            sa.Column("generated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("generated_by_name", sa.String(length=200), nullable=True),
            sa.Column("period_start", sa.String(length=40), nullable=True),
            sa.Column("period_end", sa.String(length=40), nullable=True),
            sa.Column("filters_json", sa.JSON(), nullable=True),
            sa.Column("file_format", sa.String(length=16), nullable=False, server_default="PDF"),
            sa.Column("file_name", sa.String(length=255), nullable=False),
            sa.Column("storage_path", sa.String(length=500), nullable=True),
            sa.Column("file_content_b64", sa.Text(), nullable=True),
            sa.Column("file_size_bytes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("summary_json", sa.JSON(), nullable=True),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="COMPLETED"),
            sa.Column("error_message", sa.String(length=500), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_generated_reports_company_id", "generated_reports", ["company_id"])
        op.create_index("ix_generated_reports_company_created", "generated_reports", ["company_id", "created_at"])
        op.create_index("ix_generated_reports_company_cat", "generated_reports", ["company_id", "category"])

    if "report_delivery_logs" not in existing_tables:
        op.create_table(
            "report_delivery_logs",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("schedule_id", sa.Integer(), sa.ForeignKey("scheduled_reports.id", ondelete="CASCADE"), nullable=False),
            sa.Column("report_id", sa.Integer(), sa.ForeignKey("generated_reports.id", ondelete="SET NULL"), nullable=True),
            sa.Column("scheduled_window_key", sa.String(length=80), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="SUCCESS"),
            sa.Column("recipients_json", sa.JSON(), nullable=True),
            sa.Column("error_message", sa.String(length=500), nullable=True),
            sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("schedule_id", "scheduled_window_key", name="uq_report_delivery_window"),
        )
        op.create_index("ix_report_delivery_logs_company_id", "report_delivery_logs", ["company_id"])
        op.create_index("ix_report_delivery_logs_schedule_id", "report_delivery_logs", ["schedule_id"])

    # Performance composite indexes for analytics aggregation queries
    perf_indexes = [
        ("trips", "ix_trips_company_status_end", ["company_id", "status", "actual_end_time"]),
        ("expenses", "ix_expenses_company_status_date", ["company_id", "status", "expense_date"]),
        ("payment_transactions", "ix_payment_tx_company_status_date", ["company_id", "status", "transaction_date"]),
        ("fuel_transactions", "ix_fuel_tx_company_ts", ["company_id", "timestamp"]),
        ("maintenance_records", "ix_maint_company_status_date", ["company_id", "status", "completed_date"]),
        ("documents", "ix_docs_company_verif_expiry", ["company_id", "verification_status", "expiry_date"]),
    ]
    for tbl, idx_name, cols in perf_indexes:
        if tbl in existing_tables:
            existing_idxs = {idx["name"] for idx in inspector.get_indexes(tbl)}
            tbl_cols = {c["name"] for c in inspector.get_columns(tbl)}
            if idx_name not in existing_idxs and all(col in tbl_cols for col in cols):
                op.create_index(idx_name, tbl, cols)


def downgrade() -> None:
    op.drop_table("report_delivery_logs")
    op.drop_table("generated_reports")
    op.drop_table("scheduled_reports")
    op.drop_table("saved_report_configs")
