"""Add composite performance indexes on trips, expenses, locations, and approval queue

Revision ID: e9f3a1b2c4d6
Revises: d8a2f4e6c1b9
Create Date: 2026-12-30 00:50:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e9f3a1b2c4d6"
down_revision: Union[str, None] = "d8a2f4e6c1b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_INDEX_SPECS = (
    ("ix_trips_company_status", "trips", ["company_id", "status"]),
    ("ix_trips_company_actual_start_time", "trips", ["company_id", "actual_start_time"]),
    ("ix_expenses_company_status", "expenses", ["company_id", "status"]),
    ("ix_expenses_company_created_at", "expenses", ["company_id", "created_at"]),
    ("ix_expenses_trip_expense_date", "expenses", ["trip_id", "expense_date"]),
    ("ix_vehicle_locations_company_vehicle_ts", "vehicle_locations", ["company_id", "vehicle_id", "timestamp"]),
    ("ix_vehicle_locations_company_created_at", "vehicle_locations", ["company_id", "created_at"]),
    ("ix_driver_locations_company_driver_ts", "driver_locations", ["company_id", "driver_id", "timestamp"]),
    ("ix_copilot_approval_queue_company_status", "copilot_approval_queue", ["company_id", "status"]),
    ("ix_copilot_approval_queue_company_created_at", "copilot_approval_queue", ["company_id", "created_at"]),
    ("ix_copilot_approval_queue_trip_created_at", "copilot_approval_queue", ["trip_id", "created_at"]),
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    cols_by_table: dict[str, set[str]] = {}
    existing_by_table: dict[str, set[str]] = {}

    for idx_name, table_name, cols in _INDEX_SPECS:
        if table_name not in existing_tables:
            continue
        if table_name not in cols_by_table:
            cols_by_table[table_name] = {
                c.get("name") for c in inspector.get_columns(table_name) if c.get("name")
            }
        if not all(col in cols_by_table[table_name] for col in cols):
            continue
        if table_name not in existing_by_table:
            existing_by_table[table_name] = {
                ix.get("name") for ix in inspector.get_indexes(table_name) if ix.get("name")
            }
        if idx_name not in existing_by_table[table_name]:
            op.create_index(
                idx_name,
                table_name,
                cols,
                unique=False,
                if_not_exists=True,
            )
            existing_by_table[table_name].add(idx_name)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    existing_by_table: dict[str, set[str]] = {}

    for idx_name, table_name, _ in reversed(_INDEX_SPECS):
        if table_name not in existing_tables:
            continue
        if table_name not in existing_by_table:
            existing_by_table[table_name] = {
                ix.get("name") for ix in inspector.get_indexes(table_name) if ix.get("name")
            }
        if idx_name in existing_by_table[table_name]:
            op.drop_index(
                idx_name,
                table_name=table_name,
                if_exists=True,
            )
