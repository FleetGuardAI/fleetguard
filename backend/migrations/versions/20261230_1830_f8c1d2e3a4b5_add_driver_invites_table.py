"""Add driver_invites table with strict PostgreSQL RLS

Revision ID: f8c1d2e3a4b5
Revises: e9f3a1b2c4d6
Create Date: 2026-12-30 18:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "f8c1d2e3a4b5"
down_revision: Union[str, None] = "e9f3a1b2c4d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TENANT_ORG_EXPR = (
    "(SELECT NULLIF(current_setting('app.current_company_id', true), '')::integer)"
)


def upgrade() -> None:
    op.create_table(
        "driver_invites",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("org_id", sa.Integer(), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("invite_code", sa.String(length=16), nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), nullable=True),
        sa.Column("max_uses", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("uses_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(["org_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["vehicle_id"], ["vehicles.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invite_code", name="uq_driver_invites_invite_code"),
    )
    op.create_index("ix_driver_invites_org_id", "driver_invites", ["org_id"], unique=False)
    op.create_index(
        "ix_driver_invites_created_by_user_id",
        "driver_invites",
        ["created_by_user_id"],
        unique=False,
    )
    op.create_index(
        "ix_driver_invites_invite_code",
        "driver_invites",
        ["invite_code"],
        unique=True,
    )
    op.create_index("ix_driver_invites_token_hash", "driver_invites", ["token_hash"], unique=False)
    op.create_index("ix_driver_invites_vehicle_id", "driver_invites", ["vehicle_id"], unique=False)

    if op.get_context().dialect.name == "postgresql":
        op.execute("ALTER TABLE driver_invites ENABLE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE driver_invites FORCE ROW LEVEL SECURITY;")
        op.execute("DROP POLICY IF EXISTS tenant_isolation_driver_invites ON driver_invites;")
        op.execute(f"""
            CREATE POLICY tenant_isolation_driver_invites ON driver_invites
            FOR ALL
            USING (org_id = {_TENANT_ORG_EXPR})
            WITH CHECK (org_id = {_TENANT_ORG_EXPR});
        """)
        op.execute("""
            CREATE OR REPLACE FUNCTION resolve_driver_invite_org_id(p_invite_code TEXT)
            RETURNS INTEGER
            LANGUAGE sql
            STABLE
            SECURITY DEFINER
            SET search_path = public
            AS $$
                SELECT org_id
                FROM driver_invites
                WHERE invite_code = UPPER(TRIM(p_invite_code))
                LIMIT 1;
            $$;
        """)
        op.execute("GRANT EXECUTE ON FUNCTION resolve_driver_invite_org_id(TEXT) TO PUBLIC;")


def downgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.execute("DROP FUNCTION IF EXISTS resolve_driver_invite_org_id(TEXT);")
        op.execute("DROP POLICY IF EXISTS tenant_isolation_driver_invites ON driver_invites;")
        op.execute("ALTER TABLE driver_invites NO FORCE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE driver_invites DISABLE ROW LEVEL SECURITY;")

    op.drop_index("ix_driver_invites_vehicle_id", table_name="driver_invites")
    op.drop_index("ix_driver_invites_token_hash", table_name="driver_invites")
    op.drop_index("ix_driver_invites_invite_code", table_name="driver_invites")
    op.drop_index("ix_driver_invites_created_by_user_id", table_name="driver_invites")
    op.drop_index("ix_driver_invites_org_id", table_name="driver_invites")
    op.drop_table("driver_invites")
