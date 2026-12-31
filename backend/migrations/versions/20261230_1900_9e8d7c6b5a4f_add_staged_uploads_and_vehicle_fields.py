"""Add staged_uploads table (with PostgreSQL RLS) and expanded vehicle/expense columns

Revision ID: 9e8d7c6b5a4f
Revises: f8c1d2e3a4b5
Create Date: 2026-12-30 19:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "9e8d7c6b5a4f"
down_revision: Union[str, None] = "f8c1d2e3a4b5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TENANT_ORG_EXPR = (
    "(SELECT NULLIF(current_setting('app.current_company_id', true), '')::integer)"
)


def _add_col_if_missing(table_name: str, existing_cols: set[str], column: sa.Column) -> None:
    if column.name not in existing_cols:
        op.add_column(table_name, column)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    # 1. Create staged_uploads table
    if "staged_uploads" not in tables:
        op.create_table(
            "staged_uploads",
            sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("org_id", sa.Integer(), nullable=False),
            sa.Column("uploaded_by_user_id", sa.Integer(), nullable=True),
            sa.Column("doc_category", sa.String(length=32), nullable=False),
            sa.Column("storage_path", sa.String(length=512), nullable=False),
            sa.Column("mime_type", sa.String(length=100), nullable=False),
            sa.Column("file_size_bytes", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column(
                "ocr_payload",
                sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
                nullable=True,
            ),
            sa.Column("status", sa.String(length=24), nullable=False, server_default=sa.text("'STAGED'")),
            sa.Column("linked_entity_type", sa.String(length=32), nullable=True),
            sa.Column("linked_entity_id", sa.String(length=64), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("now()"),
            ),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["org_id"], ["companies.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["uploaded_by_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_staged_uploads_org_id", "staged_uploads", ["org_id"], unique=False)
        op.create_index(
            "ix_staged_uploads_uploaded_by_user_id",
            "staged_uploads",
            ["uploaded_by_user_id"],
            unique=False,
        )
        op.create_index("ix_staged_uploads_doc_category", "staged_uploads", ["doc_category"], unique=False)
        op.create_index("ix_staged_uploads_status", "staged_uploads", ["status"], unique=False)

    if op.get_context().dialect.name == "postgresql":
        op.execute("ALTER TABLE staged_uploads ENABLE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE staged_uploads FORCE ROW LEVEL SECURITY;")
        op.execute("DROP POLICY IF EXISTS tenant_isolation_staged_uploads ON staged_uploads;")
        op.execute(f"""
            CREATE POLICY tenant_isolation_staged_uploads ON staged_uploads
            FOR ALL
            USING (org_id = {_TENANT_ORG_EXPR})
            WITH CHECK (org_id = {_TENANT_ORG_EXPR});
        """)

    # 2. Expanded vehicle operational & compliance columns (idempotent)
    if "vehicles" in tables:
        veh_cols = {c["name"] for c in inspector.get_columns("vehicles")}
        _add_col_if_missing("vehicles", veh_cols, sa.Column("chassis_number", sa.String(length=64), nullable=True))
        _add_col_if_missing("vehicles", veh_cols, sa.Column("engine_number", sa.String(length=50), nullable=True))
        _add_col_if_missing("vehicles", veh_cols, sa.Column("expected_mileage_kmpl", sa.Float(), nullable=True))
        _add_col_if_missing("vehicles", veh_cols, sa.Column("current_odometer_km", sa.Float(), nullable=True))
        _add_col_if_missing(
            "vehicles",
            veh_cols,
            sa.Column("ownership_type", sa.String(length=32), nullable=False, server_default=sa.text("'OWNED'")),
        )
        _add_col_if_missing("vehicles", veh_cols, sa.Column("insurance_expiry", sa.Date(), nullable=True))
        _add_col_if_missing("vehicles", veh_cols, sa.Column("fitness_expiry", sa.Date(), nullable=True))
        _add_col_if_missing("vehicles", veh_cols, sa.Column("puc_expiry", sa.Date(), nullable=True))
        _add_col_if_missing("vehicles", veh_cols, sa.Column("permit_expiry", sa.Date(), nullable=True))

    # 3. Direct receipt_url column on expenses (idempotent)
    if "expenses" in tables:
        exp_cols = {c["name"] for c in inspector.get_columns("expenses")}
        _add_col_if_missing("expenses", exp_cols, sa.Column("receipt_url", sa.String(length=1024), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "expenses" in tables:
        exp_cols = {c["name"] for c in inspector.get_columns("expenses")}
        if "receipt_url" in exp_cols:
            op.drop_column("expenses", "receipt_url")

    if "vehicles" in tables:
        veh_cols = {c["name"] for c in inspector.get_columns("vehicles")}
        for col in ("ownership_type", "current_odometer_km", "expected_mileage_kmpl", "chassis_number"):
            if col in veh_cols:
                op.drop_column("vehicles", col)

    if op.get_context().dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS tenant_isolation_staged_uploads ON staged_uploads;")
        op.execute("ALTER TABLE staged_uploads NO FORCE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE staged_uploads DISABLE ROW LEVEL SECURITY;")

    if "staged_uploads" in tables:
        op.drop_index("ix_staged_uploads_status", table_name="staged_uploads")
        op.drop_index("ix_staged_uploads_doc_category", table_name="staged_uploads")
        op.drop_index("ix_staged_uploads_uploaded_by_user_id", table_name="staged_uploads")
        op.drop_index("ix_staged_uploads_org_id", table_name="staged_uploads")
        op.drop_table("staged_uploads")
