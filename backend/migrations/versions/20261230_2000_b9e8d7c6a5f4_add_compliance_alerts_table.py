"""Add compliance_alerts table with PostgreSQL RLS

Revision ID: b9e8d7c6a5f4
Revises: 9e8d7c6b5a4f
Create Date: 2026-12-30 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "b9e8d7c6a5f4"
down_revision: Union[str, None] = "9e8d7c6b5a4f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TENANT_ORG_EXPR = (
    "(SELECT NULLIF(current_setting('app.current_company_id', true), '')::integer)"
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "compliance_alerts" not in tables:
        op.create_table(
            "compliance_alerts",
            sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("org_id", sa.Integer(), nullable=False),
            sa.Column("vehicle_id", sa.Integer(), nullable=False),
            sa.Column("doc_type", sa.String(length=24), nullable=False),
            sa.Column("expiry_date", sa.Date(), nullable=False),
            sa.Column(
                "status",
                sa.String(length=24),
                nullable=False,
                server_default=sa.text("'EXPIRING_SOON'"),
            ),
            sa.Column(
                "severity",
                sa.String(length=16),
                nullable=False,
                server_default=sa.text("'MEDIUM'"),
            ),
            sa.Column(
                "days_remaining",
                sa.Integer(),
                nullable=False,
                server_default=sa.text("0"),
            ),
            sa.Column("message", sa.String(length=500), nullable=False),
            sa.Column("snoozed_until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_notified_severity", sa.String(length=16), nullable=True),
            sa.Column("last_notified_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("resolved_by_user_id", sa.Integer(), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("now()"),
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("now()"),
            ),
            sa.ForeignKeyConstraint(["org_id"], ["companies.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["vehicle_id"], ["vehicles.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["resolved_by_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "org_id",
                "vehicle_id",
                "doc_type",
                "expiry_date",
                name="uq_compliance_alerts_org_veh_doc_exp",
            ),
        )
        op.create_index("ix_compliance_alerts_org_id", "compliance_alerts", ["org_id"], unique=False)
        op.create_index("ix_compliance_alerts_vehicle_id", "compliance_alerts", ["vehicle_id"], unique=False)
        op.create_index("ix_compliance_alerts_status", "compliance_alerts", ["status"], unique=False)
        op.create_index(
            "ix_compliance_alerts_org_status_snooze",
            "compliance_alerts",
            ["org_id", "status", "snoozed_until"],
            unique=False,
        )

    if op.get_context().dialect.name == "postgresql":
        op.execute("ALTER TABLE compliance_alerts ENABLE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE compliance_alerts FORCE ROW LEVEL SECURITY;")
        op.execute("DROP POLICY IF EXISTS tenant_isolation_compliance_alerts ON compliance_alerts;")
        op.execute(f"""
            CREATE POLICY tenant_isolation_compliance_alerts ON compliance_alerts
            FOR ALL
            USING (org_id = {_TENANT_ORG_EXPR})
            WITH CHECK (org_id = {_TENANT_ORG_EXPR});
        """)


def downgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS tenant_isolation_compliance_alerts ON compliance_alerts;")
        op.execute("ALTER TABLE compliance_alerts DISABLE ROW LEVEL SECURITY;")

    op.drop_index("ix_compliance_alerts_org_status_snooze", table_name="compliance_alerts")
    op.drop_index("ix_compliance_alerts_status", table_name="compliance_alerts")
    op.drop_index("ix_compliance_alerts_vehicle_id", table_name="compliance_alerts")
    op.drop_index("ix_compliance_alerts_org_id", table_name="compliance_alerts")
    op.drop_table("compliance_alerts")
