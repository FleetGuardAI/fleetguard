"""Add finding_resolutions table for Copilot operational memory with strict RLS

Revision ID: b1c2d3e4f5a6
Revises: a9b8c7d6e5f4
Create Date: 2026-12-10 01:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "b1c2d3e4f5a6"
down_revision: Union[str, None] = "a9b8c7d6e5f4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TENANT_COMPANY_EXPR = (
    "(SELECT NULLIF(current_setting('app.current_company_id', true), '')::integer)"
)


def upgrade() -> None:
    op.create_table(
        "finding_resolutions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("finding_key", sa.String(length=160), nullable=False),
        sa.Column("domain", sa.String(length=32), nullable=False),
        sa.Column("entity_type", sa.String(length=32), nullable=True),
        sa.Column("entity_id", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("reason_note", sa.String(length=500), nullable=True),
        sa.Column("snooze_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=False),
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
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "finding_key", name="uq_finding_resolutions_company_key"),
    )
    op.create_index(
        "ix_finding_resolutions_company_id",
        "finding_resolutions",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        "ix_finding_resolutions_finding_key",
        "finding_resolutions",
        ["finding_key"],
        unique=False,
    )
    op.create_index(
        "ix_finding_resolutions_snooze_until",
        "finding_resolutions",
        ["snooze_until"],
        unique=False,
    )

    if op.get_context().dialect.name == "postgresql":
        op.execute("ALTER TABLE finding_resolutions ENABLE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE finding_resolutions FORCE ROW LEVEL SECURITY;")
        op.execute(
            "DROP POLICY IF EXISTS tenant_isolation_finding_resolutions ON finding_resolutions;"
        )
        op.execute(f"""
            CREATE POLICY tenant_isolation_finding_resolutions ON finding_resolutions
            FOR ALL
            USING (company_id = {_TENANT_COMPANY_EXPR})
            WITH CHECK (company_id = {_TENANT_COMPANY_EXPR});
        """)


def downgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.execute(
            "DROP POLICY IF EXISTS tenant_isolation_finding_resolutions ON finding_resolutions;"
        )
        op.execute("ALTER TABLE finding_resolutions NO FORCE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE finding_resolutions DISABLE ROW LEVEL SECURITY;")

    op.drop_index("ix_finding_resolutions_snooze_until", table_name="finding_resolutions")
    op.drop_index("ix_finding_resolutions_finding_key", table_name="finding_resolutions")
    op.drop_index("ix_finding_resolutions_company_id", table_name="finding_resolutions")
    op.drop_table("finding_resolutions")
