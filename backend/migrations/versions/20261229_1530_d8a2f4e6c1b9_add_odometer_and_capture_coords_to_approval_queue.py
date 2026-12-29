"""Add odometer OCR and capture coordinate columns to copilot_approval_queue

Revision ID: d8a2f4e6c1b9
Revises: c7f1e2d3a4b5
Create Date: 2026-12-29 15:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d8a2f4e6c1b9"
down_revision: Union[str, None] = "c7f1e2d3a4b5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "copilot_approval_queue",
        sa.Column("odometer_km", sa.Integer(), nullable=True),
    )
    op.add_column(
        "copilot_approval_queue",
        sa.Column("odometer_image_url", sa.String(length=512), nullable=True),
    )
    op.add_column(
        "copilot_approval_queue",
        sa.Column("odometer_image_sha256", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "copilot_approval_queue",
        sa.Column("odometer_ocr_raw", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "copilot_approval_queue",
        sa.Column("captured_lat", sa.Float(), nullable=True),
    )
    op.add_column(
        "copilot_approval_queue",
        sa.Column("captured_lng", sa.Float(), nullable=True),
    )
    op.add_column(
        "copilot_approval_queue",
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_approval_queue_company_odo_sha256",
        "copilot_approval_queue",
        ["company_id", "odometer_image_sha256"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_approval_queue_company_odo_sha256",
        table_name="copilot_approval_queue",
    )
    op.drop_column("copilot_approval_queue", "captured_at")
    op.drop_column("copilot_approval_queue", "captured_lng")
    op.drop_column("copilot_approval_queue", "captured_lat")
    op.drop_column("copilot_approval_queue", "odometer_ocr_raw")
    op.drop_column("copilot_approval_queue", "odometer_image_sha256")
    op.drop_column("copilot_approval_queue", "odometer_image_url")
    op.drop_column("copilot_approval_queue", "odometer_km")
