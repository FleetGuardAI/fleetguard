"""Add copilot_approval_queue table with strict PostgreSQL RLS

Revision ID: c2d3e4f5a6b7
Revises: b1c2d3e4f5a6
Create Date: 2026-12-11 03:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "c2d3e4f5a6b7"
down_revision: Union[str, None] = "b1c2d3e4f5a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TENANT_COMPANY_EXPR = (
    "(SELECT NULLIF(current_setting('app.current_company_id', true), '')::integer)"
)


def upgrade() -> None:
    op.create_table(
        "copilot_approval_queue",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("submission_type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default=sa.text("'PENDING'")),
        sa.Column("driver_id", sa.Integer(), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), nullable=True),
        sa.Column("trip_id", sa.Integer(), nullable=True),
        sa.Column("source_channel", sa.String(length=32), nullable=False),
        sa.Column("draft_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("attachment_document_id", sa.String(length=64), nullable=True),
        sa.Column("attachment_sha256", sa.String(length=64), nullable=True),
        sa.Column("gps_lat", sa.Float(), nullable=True),
        sa.Column("gps_lng", sa.Float(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("reviewed_by", sa.Integer(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejection_reason", sa.String(length=255), nullable=True),
        sa.Column("committed_entity_type", sa.String(length=32), nullable=True),
        sa.Column("committed_entity_id", sa.String(length=64), nullable=True),
        sa.Column("committed_event_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["driver_id"], ["drivers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["vehicle_id"], ["vehicles.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["trip_id"], ["trips.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reviewed_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["committed_event_id"], ["operational_events.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "company_id",
            "idempotency_key",
            name="uq_approval_queue_company_idempotency",
        ),
    )
    op.create_index(
        "ix_copilot_approval_queue_company_id",
        "copilot_approval_queue",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        "ix_copilot_approval_queue_driver_id",
        "copilot_approval_queue",
        ["driver_id"],
        unique=False,
    )
    op.create_index(
        "ix_copilot_approval_queue_attachment_sha256",
        "copilot_approval_queue",
        ["attachment_sha256"],
        unique=False,
    )

    if op.get_context().dialect.name == "postgresql":
        op.execute(
            "CREATE INDEX ix_approval_queue_pending_company_created "
            "ON copilot_approval_queue (company_id, created_at DESC) "
            "WHERE status = 'PENDING';"
        )
        op.execute("ALTER TABLE copilot_approval_queue ENABLE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE copilot_approval_queue FORCE ROW LEVEL SECURITY;")
        op.execute(
            "DROP POLICY IF EXISTS tenant_isolation_copilot_approval_queue ON copilot_approval_queue;"
        )
        op.execute(f"""
            CREATE POLICY tenant_isolation_copilot_approval_queue ON copilot_approval_queue
            FOR ALL
            USING (company_id = {_TENANT_COMPANY_EXPR})
            WITH CHECK (company_id = {_TENANT_COMPANY_EXPR});
        """)
    else:
        op.create_index(
            "ix_approval_queue_pending_company_created",
            "copilot_approval_queue",
            ["company_id", "created_at"],
            unique=False,
        )


def downgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.execute(
            "DROP POLICY IF EXISTS tenant_isolation_copilot_approval_queue ON copilot_approval_queue;"
        )
        op.execute("ALTER TABLE copilot_approval_queue NO FORCE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE copilot_approval_queue DISABLE ROW LEVEL SECURITY;")
        op.execute("DROP INDEX IF EXISTS ix_approval_queue_pending_company_created;")
    else:
        op.drop_index(
            "ix_approval_queue_pending_company_created",
            table_name="copilot_approval_queue",
        )

    op.drop_index(
        "ix_copilot_approval_queue_attachment_sha256",
        table_name="copilot_approval_queue",
    )
    op.drop_index(
        "ix_copilot_approval_queue_driver_id",
        table_name="copilot_approval_queue",
    )
    op.drop_index(
        "ix_copilot_approval_queue_company_id",
        table_name="copilot_approval_queue",
    )
    op.drop_table("copilot_approval_queue")
