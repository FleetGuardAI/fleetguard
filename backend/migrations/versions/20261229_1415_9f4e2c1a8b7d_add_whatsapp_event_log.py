"""Add whatsapp_event_log table with strict PostgreSQL RLS

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-12-29 14:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "9f4e2c1a8b7d"
down_revision: Union[str, None] = "f6a7b8c9d0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TENANT_COMPANY_EXPR = (
    "(SELECT NULLIF(current_setting('app.current_company_id', true), '')::integer)"
)


def upgrade() -> None:
    op.create_table(
        "whatsapp_event_log",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=True),
        sa.Column("wamid", sa.String(length=128), nullable=True),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("approval_id", sa.String(length=64), nullable=True),
        sa.Column("phone_e164", sa.String(length=32), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("wamid", name="uq_whatsapp_event_log_wamid"),
    )
    op.create_index(
        "ix_whatsapp_event_log_company_id",
        "whatsapp_event_log",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        "ix_whatsapp_event_log_wamid",
        "whatsapp_event_log",
        ["wamid"],
        unique=True,
    )
    op.create_index(
        "ix_whatsapp_event_log_approval_id",
        "whatsapp_event_log",
        ["approval_id"],
        unique=False,
    )
    op.create_index(
        "ix_whatsapp_event_log_phone_e164",
        "whatsapp_event_log",
        ["phone_e164"],
        unique=False,
    )
    op.create_index(
        "ix_whatsapp_event_log_company_created",
        "whatsapp_event_log",
        ["company_id", "created_at"],
        unique=False,
    )

    if op.get_context().dialect.name == "postgresql":
        op.execute("ALTER TABLE whatsapp_event_log ENABLE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE whatsapp_event_log FORCE ROW LEVEL SECURITY;")
        op.execute(
            "DROP POLICY IF EXISTS tenant_isolation_whatsapp_event_log ON whatsapp_event_log;"
        )
        op.execute(f"""
            CREATE POLICY tenant_isolation_whatsapp_event_log ON whatsapp_event_log
            FOR ALL
            USING (company_id = {_TENANT_COMPANY_EXPR})
            WITH CHECK (company_id = {_TENANT_COMPANY_EXPR});
        """)


def downgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.execute(
            "DROP POLICY IF EXISTS tenant_isolation_whatsapp_event_log ON whatsapp_event_log;"
        )
        op.execute("ALTER TABLE whatsapp_event_log NO FORCE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE whatsapp_event_log DISABLE ROW LEVEL SECURITY;")

    op.drop_index(
        "ix_whatsapp_event_log_company_created",
        table_name="whatsapp_event_log",
    )
    op.drop_index(
        "ix_whatsapp_event_log_phone_e164",
        table_name="whatsapp_event_log",
    )
    op.drop_index(
        "ix_whatsapp_event_log_approval_id",
        table_name="whatsapp_event_log",
    )
    op.drop_index(
        "ix_whatsapp_event_log_wamid",
        table_name="whatsapp_event_log",
    )
    op.drop_index(
        "ix_whatsapp_event_log_company_id",
        table_name="whatsapp_event_log",
    )
    op.drop_table("whatsapp_event_log")
