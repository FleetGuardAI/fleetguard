"""Upgrade IAM audit logs to enterprise hash-chained audit trail with security alerts and retention policies.

Revision ID: h2b3c4d5e6f7
Revises: g1a2b3c4d5e6
Create Date: 2026-12-03 12:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "h2b3c4d5e6f7"
down_revision: Union[str, None] = "g1a2b3c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = set(inspector.get_table_names())
    dialect = conn.dialect.name

    if "iam_audit_logs" in existing_tables:
        existing_cols = {col["name"] for col in inspector.get_columns("iam_audit_logs")}
        new_cols = [
            ("event_uuid", sa.String(length=36)),
            ("actor_name", sa.String(length=255)),
            ("actor_identity_type", sa.String(length=30)),
            ("actor_role", sa.String(length=100)),
            ("actor_department", sa.String(length=120)),
            ("action_label", sa.String(length=160)),
            ("category", sa.String(length=50)),
            ("resource_name", sa.String(length=255)),
            ("description", sa.Text()),
            ("device_info", sa.String(length=255)),
            ("source_app", sa.String(length=40)),
            ("request_id", sa.String(length=64)),
            ("endpoint", sa.String(length=255)),
            ("http_method", sa.String(length=16)),
            ("failure_reason", sa.String(length=500)),
            ("severity", sa.String(length=20)),
            ("metadata_json", sa.JSON()),
            ("prev_hash", sa.String(length=64)),
            ("event_hash", sa.String(length=64)),
        ]
        for col_name, col_type in new_cols:
            if col_name not in existing_cols:
                op.add_column("iam_audit_logs", sa.Column(col_name, col_type, nullable=True))

        # Backfill event_uuid and category/severity defaults for pre-existing rows before adding indexes
        if dialect == "postgresql":
            op.execute(
                "UPDATE iam_audit_logs SET event_uuid = COALESCE(event_uuid, md5(id::text || '-' || clock_timestamp()::text)), "
                "category = COALESCE(category, 'USER_MANAGEMENT'), "
                "severity = COALESCE(severity, 'INFO') "
                "WHERE event_uuid IS NULL OR category IS NULL OR severity IS NULL"
            )
        else:
            op.execute(
                "UPDATE iam_audit_logs SET event_uuid = COALESCE(event_uuid, 'legacy-' || id), "
                "category = COALESCE(category, 'USER_MANAGEMENT'), "
                "severity = COALESCE(severity, 'INFO') "
                "WHERE event_uuid IS NULL OR category IS NULL OR severity IS NULL"
            )

        existing_indexes = {idx["name"] for idx in inspector.get_indexes("iam_audit_logs")}
        idx_defs = [
            ("ix_iam_audit_logs_event_uuid", ["event_uuid"], True),
            ("ix_iam_audit_logs_actor_user_id", ["actor_user_id"], False),
            ("ix_iam_audit_logs_target_user_id", ["target_user_id"], False),
            ("ix_iam_audit_logs_actor_identity_type", ["actor_identity_type"], False),
            ("ix_iam_audit_logs_category", ["category"], False),
            ("ix_iam_audit_logs_resource_type", ["resource_type"], False),
            ("ix_iam_audit_logs_source_app", ["source_app"], False),
            ("ix_iam_audit_logs_request_id", ["request_id"], False),
            ("ix_iam_audit_logs_result", ["result"], False),
            ("ix_iam_audit_logs_severity", ["severity"], False),
            ("ix_iam_audit_logs_event_hash", ["event_hash"], False),
            ("ix_iam_audit_logs_created_at", ["created_at"], False),
            ("ix_iam_audit_logs_company_created", ["company_id", "created_at"], False),
            ("ix_iam_audit_logs_company_category_created", ["company_id", "category", "created_at"], False),
            ("ix_iam_audit_logs_company_request_id", ["company_id", "request_id"], False),
            ("ix_iam_audit_logs_company_result_created", ["company_id", "result", "created_at"], False),
        ]
        for idx_name, cols, is_unique in idx_defs:
            if idx_name not in existing_indexes:
                op.create_index(idx_name, "iam_audit_logs", cols, unique=is_unique)

        if dialect == "postgresql":
            op.execute(
                """
                CREATE OR REPLACE FUNCTION prevent_iam_audit_log_update()
                RETURNS trigger AS $$
                BEGIN
                    RAISE EXCEPTION 'iam_audit_logs is append-only and immutable';
                END;
                $$ LANGUAGE plpgsql;
                """
            )
            op.execute("DROP TRIGGER IF EXISTS trg_iam_audit_logs_immutable_update ON iam_audit_logs")
            op.execute(
                """
                CREATE TRIGGER trg_iam_audit_logs_immutable_update
                BEFORE UPDATE ON iam_audit_logs
                FOR EACH ROW
                EXECUTE FUNCTION prevent_iam_audit_log_update();
                """
            )

    if "audit_security_alerts" not in existing_tables:
        op.create_table(
            "audit_security_alerts",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("rule_code", sa.String(length=80), nullable=False),
            sa.Column("severity", sa.String(length=20), nullable=False, server_default="MEDIUM"),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="OPEN"),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("actor_email", sa.String(length=255), nullable=True),
            sa.Column("actor_name", sa.String(length=255), nullable=True),
            sa.Column("ip_address", sa.String(length=64), nullable=True),
            sa.Column("source_app", sa.String(length=40), nullable=True),
            sa.Column("occurrence_count", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("related_event_ids", sa.JSON(), nullable=True),
            sa.Column("detection_metadata", sa.JSON(), nullable=True),
            sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("resolution_notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_audit_security_alerts_company_id", "audit_security_alerts", ["company_id"])
        op.create_index("ix_audit_security_alerts_company_status", "audit_security_alerts", ["company_id", "status", "last_seen_at"])
        op.create_index("ix_audit_security_alerts_rule_code", "audit_security_alerts", ["rule_code"])

    if "audit_retention_policies" not in existing_tables:
        op.create_table(
            "audit_retention_policies",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, unique=True),
            sa.Column("hot_retention_days", sa.Integer(), nullable=False, server_default="365"),
            sa.Column("archive_retention_days", sa.Integer(), nullable=False, server_default="2555"),
            sa.Column("auto_archive_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("brute_force_threshold", sa.Integer(), nullable=False, server_default="5"),
            sa.Column("forbidden_burst_threshold", sa.Integer(), nullable=False, server_default="5"),
            sa.Column("window_minutes", sa.Integer(), nullable=False, server_default="15"),
            sa.Column("last_archived_before", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_integrity_check_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_integrity_status", sa.String(length=40), nullable=True),
            sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_audit_retention_policies_company_id", "audit_retention_policies", ["company_id"], unique=True)


def downgrade() -> None:
    conn = op.get_bind()
    if conn.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_iam_audit_logs_immutable_update ON iam_audit_logs")
        op.execute("DROP FUNCTION IF EXISTS prevent_iam_audit_log_update()")
    op.drop_table("audit_retention_policies")
    op.drop_table("audit_security_alerts")
