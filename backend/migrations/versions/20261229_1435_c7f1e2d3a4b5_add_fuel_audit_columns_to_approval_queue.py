"""Add fuel audit columns to copilot_approval_queue

Revision ID: c7f1e2d3a4b5
Revises: 9f4e2c1a8b7d
Create Date: 2026-12-29 14:35:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "c7f1e2d3a4b5"
down_revision: Union[str, None] = "9f4e2c1a8b7d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
    op.add_column(
        "copilot_approval_queue",
        sa.Column("bill_number", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "copilot_approval_queue",
        sa.Column("audit_flags", json_type, nullable=True),
    )
    op.add_column(
        "copilot_approval_queue",
        sa.Column(
            "rupee_impact_inr",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "copilot_approval_queue",
        sa.Column("explanation", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "copilot_approval_queue",
        sa.Column("audit_metadata", json_type, nullable=True),
    )
    op.create_index(
        "ix_copilot_approval_queue_bill_number",
        "copilot_approval_queue",
        ["bill_number"],
        unique=False,
    )
    op.create_index(
        "ix_approval_queue_company_bill_number",
        "copilot_approval_queue",
        ["company_id", "bill_number"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_approval_queue_company_bill_number",
        table_name="copilot_approval_queue",
    )
    op.drop_index(
        "ix_copilot_approval_queue_bill_number",
        table_name="copilot_approval_queue",
    )
    op.drop_column("copilot_approval_queue", "audit_metadata")
    op.drop_column("copilot_approval_queue", "explanation")
    op.drop_column("copilot_approval_queue", "rupee_impact_inr")
    op.drop_column("copilot_approval_queue", "audit_flags")
    op.drop_column("copilot_approval_queue", "bill_number")
