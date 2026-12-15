"""Add geocode_cache table with unique (lat_grid, lng_grid) index

Revision ID: a6b7c8d9e0f1
Revises: f5a6b7c8d9e0
Create Date: 2026-12-16 04:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a6b7c8d9e0f1"
down_revision: Union[str, None] = "f5a6b7c8d9e0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "geocode_cache",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("lat_grid", sa.Float(), nullable=False),
        sa.Column("lng_grid", sa.Float(), nullable=False),
        sa.Column("formatted_address", sa.String(length=500), nullable=True),
        sa.Column("city", sa.String(length=150), nullable=True),
        sa.Column("state", sa.String(length=150), nullable=True),
        sa.Column("provider", sa.String(length=50), nullable=False, server_default="google"),
        sa.Column("raw_payload", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("lat_grid", "lng_grid", name="uq_geocode_cache_lat_lng_grid"),
    )
    op.create_index(
        "ix_geocode_cache_lat_lng_grid",
        "geocode_cache",
        ["lat_grid", "lng_grid"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_geocode_cache_lat_lng_grid", table_name="geocode_cache")
    op.drop_table("geocode_cache")
