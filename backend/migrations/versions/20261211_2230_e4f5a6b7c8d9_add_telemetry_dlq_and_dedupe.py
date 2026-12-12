"""Add telemetry_dead_letter_queue table, OES dedupe constraint, and monotonic fuel watermark

Revision ID: e4f5a6b7c8d9
Revises: d3e4f5a6b7c8
Create Date: 2026-12-11 22:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "e4f5a6b7c8d9"
down_revision: Union[str, None] = "d3e4f5a6b7c8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TENANT_COMPANY_EXPR = (
    "(SELECT NULLIF(current_setting('app.current_company_id', true), '')::integer)"
)


def upgrade() -> None:
    op.add_column(
        "operational_events",
        sa.Column("external_event_key", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "ix_operational_events_external_event_key",
        "operational_events",
        ["external_event_key"],
        unique=False,
    )
    op.create_index(
        "uq_operational_events_company_external_key",
        "operational_events",
        ["company_id", "external_event_key"],
        unique=True,
        postgresql_where=sa.text("external_event_key IS NOT NULL"),
        sqlite_where=sa.text("external_event_key IS NOT NULL"),
    )

    op.add_column(
        "fuel_states",
        sa.Column("last_event_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "telemetry_dead_letter_queue",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=True),
        sa.Column("device_id", sa.String(length=128), nullable=False),
        sa.Column("external_event_key", sa.String(length=64), nullable=False),
        sa.Column(
            "raw_payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("failure_stage", sa.String(length=32), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=False),
        sa.Column("error_detail", sa.String(length=500), nullable=True),
        sa.Column("retry_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "status",
            sa.String(length=24),
            server_default=sa.text("'QUARANTINED'"),
            nullable=False,
        ),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("replayed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_telemetry_dead_letter_queue_company_id",
        "telemetry_dead_letter_queue",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        "ix_telemetry_dead_letter_queue_device_id",
        "telemetry_dead_letter_queue",
        ["device_id"],
        unique=False,
    )
    op.create_index(
        "ix_telemetry_dead_letter_queue_external_event_key",
        "telemetry_dead_letter_queue",
        ["external_event_key"],
        unique=False,
    )
    op.create_index(
        "ix_telemetry_dead_letter_queue_occurred_at",
        "telemetry_dead_letter_queue",
        ["occurred_at"],
        unique=False,
    )
    op.create_index(
        "ix_telemetry_dlq_company_status_occurred",
        "telemetry_dead_letter_queue",
        ["company_id", "status", "occurred_at", "received_at"],
        unique=False,
    )

    if op.get_context().dialect.name == "postgresql":
        op.execute("ALTER TABLE telemetry_dead_letter_queue ENABLE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE telemetry_dead_letter_queue FORCE ROW LEVEL SECURITY;")
        op.execute(
            "DROP POLICY IF EXISTS tenant_isolation_telemetry_dlq ON telemetry_dead_letter_queue;"
        )
        op.execute(f"""
            CREATE POLICY tenant_isolation_telemetry_dlq ON telemetry_dead_letter_queue
            FOR ALL
            USING (company_id = {_TENANT_COMPANY_EXPR})
            WITH CHECK (company_id = {_TENANT_COMPANY_EXPR});
        """)


def downgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.execute(
            "DROP POLICY IF EXISTS tenant_isolation_telemetry_dlq ON telemetry_dead_letter_queue;"
        )
        op.execute("ALTER TABLE telemetry_dead_letter_queue NO FORCE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE telemetry_dead_letter_queue DISABLE ROW LEVEL SECURITY;")

    op.drop_index(
        "ix_telemetry_dlq_company_status_occurred",
        table_name="telemetry_dead_letter_queue",
    )
    op.drop_index(
        "ix_telemetry_dead_letter_queue_occurred_at",
        table_name="telemetry_dead_letter_queue",
    )
    op.drop_index(
        "ix_telemetry_dead_letter_queue_external_event_key",
        table_name="telemetry_dead_letter_queue",
    )
    op.drop_index(
        "ix_telemetry_dead_letter_queue_device_id",
        table_name="telemetry_dead_letter_queue",
    )
    op.drop_index(
        "ix_telemetry_dead_letter_queue_company_id",
        table_name="telemetry_dead_letter_queue",
    )
    op.drop_table("telemetry_dead_letter_queue")

    op.drop_column("fuel_states", "last_event_at")

    op.drop_index(
        "uq_operational_events_company_external_key",
        table_name="operational_events",
    )
    op.drop_index(
        "ix_operational_events_external_event_key",
        table_name="operational_events",
    )
    op.drop_column("operational_events", "external_event_key")
