"""Add ulip_verification_records and fastag_toll_transactions with strict PostgreSQL RLS

Revision ID: d3e4f5a6b7c8
Revises: c2d3e4f5a6b7
Create Date: 2026-12-11 04:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "d3e4f5a6b7c8"
down_revision: Union[str, None] = "c2d3e4f5a6b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TENANT_COMPANY_EXPR = (
    "(SELECT NULLIF(current_setting('app.current_company_id', true), '')::integer)"
)


def upgrade() -> None:
    op.create_table(
        "ulip_verification_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("entity_type", sa.String(length=16), nullable=False),
        sa.Column("entity_id", sa.Integer(), nullable=False),
        sa.Column("lookup_key_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column(
            "verified_payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("operational_event_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["operational_event_id"], ["operational_events.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_ulip_verification_records_company_id",
        "ulip_verification_records",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        "ix_ulip_verification_records_entity_id",
        "ulip_verification_records",
        ["entity_id"],
        unique=False,
    )
    op.create_index(
        "ix_ulip_verif_company_entity_fetched",
        "ulip_verification_records",
        ["company_id", "source", "entity_type", "entity_id", "fetched_at"],
        unique=False,
    )

    op.create_table(
        "fastag_toll_transactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), nullable=False),
        sa.Column("trip_id", sa.Integer(), nullable=True),
        sa.Column("plaza_code", sa.String(length=64), nullable=False),
        sa.Column("plaza_name", sa.String(length=160), nullable=False),
        sa.Column("plaza_lat", sa.Float(), nullable=True),
        sa.Column("plaza_lng", sa.Float(), nullable=True),
        sa.Column("toll_amount_inr", sa.Float(), nullable=False),
        sa.Column("crossed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("external_txn_id", sa.String(length=128), nullable=False),
        sa.Column("reconciliation_status", sa.String(length=24), nullable=False),
        sa.Column("operational_event_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["vehicle_id"], ["vehicles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["trip_id"], ["trips.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["operational_event_id"], ["operational_events.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "company_id",
            "external_txn_id",
            name="uq_fastag_company_external_txn",
        ),
    )
    op.create_index(
        "ix_fastag_toll_transactions_company_id",
        "fastag_toll_transactions",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        "ix_fastag_toll_transactions_vehicle_id",
        "fastag_toll_transactions",
        ["vehicle_id"],
        unique=False,
    )
    op.create_index(
        "ix_fastag_toll_transactions_trip_id",
        "fastag_toll_transactions",
        ["trip_id"],
        unique=False,
    )
    op.create_index(
        "ix_fastag_toll_transactions_crossed_at",
        "fastag_toll_transactions",
        ["crossed_at"],
        unique=False,
    )

    if op.get_context().dialect.name == "postgresql":
        for table_name in ("ulip_verification_records", "fastag_toll_transactions"):
            op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY;")
            op.execute(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY;")
            op.execute(f"DROP POLICY IF EXISTS tenant_isolation_{table_name} ON {table_name};")
            op.execute(f"""
                CREATE POLICY tenant_isolation_{table_name} ON {table_name}
                FOR ALL
                USING (company_id = {_TENANT_COMPANY_EXPR})
                WITH CHECK (company_id = {_TENANT_COMPANY_EXPR});
            """)


def downgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        for table_name in ("fastag_toll_transactions", "ulip_verification_records"):
            op.execute(f"DROP POLICY IF EXISTS tenant_isolation_{table_name} ON {table_name};")
            op.execute(f"ALTER TABLE {table_name} NO FORCE ROW LEVEL SECURITY;")
            op.execute(f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY;")

    op.drop_index("ix_fastag_toll_transactions_crossed_at", table_name="fastag_toll_transactions")
    op.drop_index("ix_fastag_toll_transactions_trip_id", table_name="fastag_toll_transactions")
    op.drop_index("ix_fastag_toll_transactions_vehicle_id", table_name="fastag_toll_transactions")
    op.drop_index("ix_fastag_toll_transactions_company_id", table_name="fastag_toll_transactions")
    op.drop_table("fastag_toll_transactions")

    op.drop_index("ix_ulip_verif_company_entity_fetched", table_name="ulip_verification_records")
    op.drop_index("ix_ulip_verification_records_entity_id", table_name="ulip_verification_records")
    op.drop_index("ix_ulip_verification_records_company_id", table_name="ulip_verification_records")
    op.drop_table("ulip_verification_records")
