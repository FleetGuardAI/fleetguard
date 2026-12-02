"""Add location attribution and idempotency fields.

Revision ID: f7a8b9c0d1e2
Revises: e1f2a3b4c5d6
Create Date: 2026-12-02 18:30:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f7a8b9c0d1e2"
down_revision: Union[str, None] = "e1f2a3b4c5d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = {column["name"] for column in inspector.get_columns("driver_locations")}
    indexes = {index["name"] for index in inspector.get_indexes("driver_locations")}

    if "vehicle_id" not in columns:
        op.add_column(
            "driver_locations",
            sa.Column("vehicle_id", sa.Integer(), nullable=True),
        )
        op.create_foreign_key(
            "fk_driver_locations_vehicle_id_vehicles",
            "driver_locations",
            "vehicles",
            ["vehicle_id"],
            ["id"],
            ondelete="SET NULL",
        )
    if "device_id" not in columns:
        op.add_column("driver_locations", sa.Column("device_id", sa.String(length=100), nullable=True))
    if "altitude" not in columns:
        op.add_column("driver_locations", sa.Column("altitude", sa.Float(), nullable=True))
    if "sequence_number" not in columns:
        op.add_column("driver_locations", sa.Column("sequence_number", sa.Integer(), nullable=True))
    if "event_fingerprint" not in columns:
        op.add_column("driver_locations", sa.Column("event_fingerprint", sa.String(length=64), nullable=True))

    indexes = {index["name"] for index in inspector.get_indexes("driver_locations")}
    if "ix_driver_locations_vehicle_id" not in indexes:
        op.create_index("ix_driver_locations_vehicle_id", "driver_locations", ["vehicle_id"], unique=False)
    if "ix_driver_locations_event_fingerprint" not in indexes:
        op.create_index(
            "ix_driver_locations_event_fingerprint",
            "driver_locations",
            ["event_fingerprint"],
            unique=True,
        )


def downgrade() -> None:
    op.drop_index("ix_driver_locations_event_fingerprint", table_name="driver_locations")
    op.drop_index("ix_driver_locations_vehicle_id", table_name="driver_locations")
    op.drop_constraint(
        "fk_driver_locations_vehicle_id_vehicles",
        "driver_locations",
        type_="foreignkey",
    )
    op.drop_column("driver_locations", "event_fingerprint")
    op.drop_column("driver_locations", "sequence_number")
    op.drop_column("driver_locations", "altitude")
    op.drop_column("driver_locations", "device_id")
    op.drop_column("driver_locations", "vehicle_id")
