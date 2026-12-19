"""Add subscription plans, company subscriptions, history, plan requests, and company location fields.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-19 10:00:00.000000

Safely creates subscription tables, seeds STARTER/GROWTH/PRO/LEGACY plans, and assigns
all pre-existing companies without a subscription record to LEGACY so existing access is preserved.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Sequence, Union

from alembic import op
import sqlalchemy as sa

logger = logging.getLogger("alembic.runtime.migration")

revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _pg_col_is_tz_aware(bind: Any, table_name: str, column_name: str, default: bool = True) -> bool:
    if bind.dialect.name != "postgresql":
        return default
    row = bind.execute(
        sa.text(
            """
            SELECT data_type
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = :table_name
              AND column_name = :column_name
            LIMIT 1
            """
        ),
        {"table_name": table_name, "column_name": column_name},
    ).fetchone()
    if not row or not row[0]:
        return default
    dt_str = str(row[0]).lower()
    return "with time zone" in dt_str or dt_str == "timestamptz"


def _add_col_if_missing(table_name: str, existing_cols: set[str], column: sa.Column) -> None:
    if column.name not in existing_cols:
        op.add_column(table_name, column)


def _create_idx_if_missing(table_name: str, existing_idxs: set[str], idx_name: str, cols: list[str], unique: bool = False) -> None:
    if idx_name not in existing_idxs:
        op.create_index(idx_name, table_name, cols, unique=unique)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    is_sqlite = bind.dialect.name == "sqlite"

    # 1. Extend companies table safely with business location metadata
    if "companies" in tables:
        comp_cols = {c["name"] for c in inspector.get_columns("companies")}
        _add_col_if_missing("companies", comp_cols, sa.Column("business_address", sa.Text(), nullable=True))
        _add_col_if_missing("companies", comp_cols, sa.Column("city", sa.String(length=120), nullable=True))
        _add_col_if_missing("companies", comp_cols, sa.Column("state", sa.String(length=120), nullable=True))
        _add_col_if_missing("companies", comp_cols, sa.Column("country", sa.String(length=120), nullable=True))

    # 2. Index vehicles(company_id, status) for transaction-safe active vehicle counting
    if "vehicles" in tables:
        veh_idxs = {i["name"] for i in inspector.get_indexes("vehicles")}
        _create_idx_if_missing("vehicles", veh_idxs, "ix_vehicles_company_status", ["company_id", "status"])

    # 3. Create subscription_plans
    if "subscription_plans" not in tables:
        op.create_table(
            "subscription_plans",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("plan_code", sa.String(length=50), nullable=False, unique=True),
            sa.Column("name", sa.String(length=120), nullable=False),
            sa.Column("tagline", sa.String(length=255), nullable=True),
            sa.Column("badge", sa.String(length=50), nullable=True),
            sa.Column("price_per_vehicle", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
            sa.Column("currency", sa.String(length=10), nullable=False, server_default="INR"),
            sa.Column("gst_percent", sa.Numeric(5, 2), nullable=False, server_default="18.00"),
            sa.Column("recommended_min_vehicles", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("recommended_max_vehicles", sa.Integer(), nullable=True),
            sa.Column("feature_entitlements", sa.JSON(), nullable=False),
            sa.Column("feature_highlights", sa.JSON(), nullable=False),
            sa.Column("display_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("is_public", sa.Boolean(), nullable=False, server_default=sa.text("1" if is_sqlite else "true")),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("1" if is_sqlite else "true")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
        op.create_index(op.f("ix_subscription_plans_plan_code"), "subscription_plans", ["plan_code"], unique=True)

    # 4. Create company_subscriptions
    if "company_subscriptions" not in tables:
        op.create_table(
            "company_subscriptions",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, unique=True),
            sa.Column("plan_id", sa.Integer(), sa.ForeignKey("subscription_plans.id"), nullable=False),
            sa.Column("vehicle_limit", sa.Integer(), nullable=False, server_default="10"),
            sa.Column("subscription_status", sa.String(length=30), nullable=False, server_default="ACTIVE"),
            sa.Column("start_date", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("expiry_date", sa.DateTime(timezone=True), nullable=True),
            sa.Column("monthly_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
            sa.Column("admin_notes", sa.Text(), nullable=True),
            sa.Column("created_by_admin_id", sa.Integer(), sa.ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("updated_by_admin_id", sa.Integer(), sa.ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
        op.create_index(op.f("ix_company_subscriptions_company_id"), "company_subscriptions", ["company_id"], unique=True)
        op.create_index(op.f("ix_company_subscriptions_plan_id"), "company_subscriptions", ["plan_id"])
        op.create_index(op.f("ix_company_subscriptions_subscription_status"), "company_subscriptions", ["subscription_status"])
        op.create_index("ix_company_subscriptions_company_status", "company_subscriptions", ["company_id", "subscription_status"])

    # 5. Create subscription_history
    if "subscription_history" not in tables:
        op.create_table(
            "subscription_history",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("subscription_id", sa.Integer(), sa.ForeignKey("company_subscriptions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("plan_id", sa.Integer(), sa.ForeignKey("subscription_plans.id"), nullable=False),
            sa.Column("previous_plan_code", sa.String(length=50), nullable=True),
            sa.Column("new_plan_code", sa.String(length=50), nullable=False),
            sa.Column("previous_vehicle_limit", sa.Integer(), nullable=True),
            sa.Column("new_vehicle_limit", sa.Integer(), nullable=False),
            sa.Column("previous_status", sa.String(length=30), nullable=True),
            sa.Column("new_status", sa.String(length=30), nullable=False),
            sa.Column("monthly_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
            sa.Column("change_reason", sa.Text(), nullable=True),
            sa.Column("changed_by_admin_id", sa.Integer(), sa.ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
        op.create_index(op.f("ix_subscription_history_company_id"), "subscription_history", ["company_id"])
        op.create_index(op.f("ix_subscription_history_subscription_id"), "subscription_history", ["subscription_id"])
        op.create_index("ix_subscription_history_company_created", "subscription_history", ["company_id", "created_at"])

    # 6. Create subscription_requests
    if "subscription_requests" not in tables:
        op.create_table(
            "subscription_requests",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("request_id", sa.String(length=40), nullable=False, unique=True),
            sa.Column("company_name", sa.String(length=255), nullable=False),
            sa.Column("contact_person_name", sa.String(length=255), nullable=False),
            sa.Column("email", sa.String(length=255), nullable=False),
            sa.Column("phone_number", sa.String(length=25), nullable=False),
            sa.Column("city", sa.String(length=120), nullable=False),
            sa.Column("state", sa.String(length=120), nullable=False),
            sa.Column("country", sa.String(length=120), nullable=False, server_default="India"),
            sa.Column("plan_id", sa.Integer(), sa.ForeignKey("subscription_plans.id"), nullable=False),
            sa.Column("plan_code", sa.String(length=50), nullable=False),
            sa.Column("price_per_truck", sa.Numeric(12, 2), nullable=False),
            sa.Column("requested_vehicle_quantity", sa.Integer(), nullable=False),
            sa.Column("estimated_monthly_amount", sa.Numeric(12, 2), nullable=False),
            sa.Column("additional_requirements", sa.Text(), nullable=True),
            sa.Column("request_status", sa.String(length=30), nullable=False, server_default="PENDING"),
            sa.Column("created_company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="SET NULL"), nullable=True),
            sa.Column("admin_notes", sa.Text(), nullable=True),
            sa.Column("processed_by_admin_id", sa.Integer(), sa.ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("dedupe_fingerprint", sa.String(length=64), nullable=False),
            sa.Column("google_sheet_sync_status", sa.String(length=30), nullable=False, server_default="PENDING"),
            sa.Column("google_sheet_row_number", sa.Integer(), nullable=True),
            sa.Column("google_sheet_sync_attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("google_sheet_last_error", sa.Text(), nullable=True),
            sa.Column("google_sheet_last_synced_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
        op.create_index(op.f("ix_subscription_requests_request_id"), "subscription_requests", ["request_id"], unique=True)
        op.create_index(op.f("ix_subscription_requests_email"), "subscription_requests", ["email"])
        op.create_index(op.f("ix_subscription_requests_phone_number"), "subscription_requests", ["phone_number"])
        op.create_index(op.f("ix_subscription_requests_plan_id"), "subscription_requests", ["plan_id"])
        op.create_index(op.f("ix_subscription_requests_plan_code"), "subscription_requests", ["plan_code"])
        op.create_index(op.f("ix_subscription_requests_request_status"), "subscription_requests", ["request_status"])
        op.create_index(op.f("ix_subscription_requests_created_company_id"), "subscription_requests", ["created_company_id"])
        op.create_index(op.f("ix_subscription_requests_dedupe_fingerprint"), "subscription_requests", ["dedupe_fingerprint"])
        op.create_index("ix_sub_requests_status_created", "subscription_requests", ["request_status", "created_at"])
        op.create_index("ix_sub_requests_dedupe_status", "subscription_requests", ["dedupe_fingerprint", "request_status"])

    # 7. Seed default plans + grandfather all pre-existing companies onto LEGACY
    from services.subscription_catalog import DEFAULT_PLANS

    plans_table = sa.table(
        "subscription_plans",
        sa.column("id", sa.Integer),
        sa.column("plan_code", sa.String),
        sa.column("name", sa.String),
        sa.column("tagline", sa.String),
        sa.column("badge", sa.String),
        sa.column("price_per_vehicle", sa.Numeric),
        sa.column("currency", sa.String),
        sa.column("gst_percent", sa.Numeric),
        sa.column("recommended_min_vehicles", sa.Integer),
        sa.column("recommended_max_vehicles", sa.Integer),
        sa.column("feature_entitlements", sa.JSON),
        sa.column("feature_highlights", sa.JSON),
        sa.column("display_order", sa.Integer),
        sa.column("is_public", sa.Boolean),
        sa.column("is_active", sa.Boolean),
    )

    existing_plan_codes = {
        r[0] for r in bind.execute(sa.text("SELECT plan_code FROM subscription_plans")).fetchall()
    }
    for spec in DEFAULT_PLANS:
        if spec["plan_code"] not in existing_plan_codes:
            bind.execute(plans_table.insert().values(**spec))

    legacy_row = bind.execute(
        sa.text("SELECT id FROM subscription_plans WHERE plan_code = 'LEGACY' LIMIT 1")
    ).fetchone()
    if legacy_row and "companies" in tables:
        legacy_plan_id = int(legacy_row[0])
        now_utc = datetime.now(timezone.utc)
        start_tz = _pg_col_is_tz_aware(bind, "company_subscriptions", "start_date", default=True)
        norm_now = now_utc if (start_tz or is_sqlite) else now_utc.replace(tzinfo=None)
        if is_sqlite:
            norm_now = now_utc.replace(tzinfo=None)

        existing_sub_cids = {
            r[0] for r in bind.execute(sa.text("SELECT company_id FROM company_subscriptions")).fetchall()
        }
        all_companies = bind.execute(sa.text("SELECT id FROM companies")).fetchall()
        subs_table = sa.table(
            "company_subscriptions",
            sa.column("company_id", sa.Integer),
            sa.column("plan_id", sa.Integer),
            sa.column("vehicle_limit", sa.Integer),
            sa.column("subscription_status", sa.String),
            sa.column("start_date", sa.DateTime),
            sa.column("monthly_amount", sa.Numeric),
            sa.column("admin_notes", sa.Text),
        )
        grandfathered = 0
        for (cid,) in all_companies:
            if cid in existing_sub_cids:
                continue
            active_veh = 0
            if "vehicles" in tables:
                active_veh = bind.execute(
                    sa.text("SELECT COUNT(id) FROM vehicles WHERE company_id = :cid AND status = 'ACTIVE'"),
                    {"cid": cid},
                ).scalar() or 0
            limit_val = max(100, int(active_veh) + 50)
            bind.execute(
                subs_table.insert().values(
                    company_id=cid,
                    plan_id=legacy_plan_id,
                    vehicle_limit=limit_val,
                    subscription_status="ACTIVE",
                    start_date=norm_now,
                    monthly_amount=Decimal("0.00"),
                    admin_notes="Grandfathered pre-subscription tenant access preserved during SaaS rollout.",
                )
            )
            grandfathered += 1
        logger.info("[MIGRATION e5f6a7b8c9d0] Seeded subscription plans and grandfathered %d existing companies onto LEGACY", grandfathered)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    for tbl in ("subscription_requests", "subscription_history", "company_subscriptions", "subscription_plans"):
        if tbl in tables:
            op.drop_table(tbl)

    if "vehicles" in tables:
        veh_idxs = {i["name"] for i in inspector.get_indexes("vehicles")}
        if "ix_vehicles_company_status" in veh_idxs:
            op.drop_index("ix_vehicles_company_status", table_name="vehicles")

    if "companies" in tables:
        comp_cols = {c["name"] for c in inspector.get_columns("companies")}
        for col in ("country", "state", "city", "business_address"):
            if col in comp_cols:
                op.drop_column("companies", col)
