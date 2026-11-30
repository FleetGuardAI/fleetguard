"""add fuel specific columns to expenses table

Revision ID: e2f3a4b5c6d7
Revises: d1e2f3a4b5c6
Create Date: 2026-11-30 22:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'e2f3a4b5c6d7'
down_revision: Union[str, None] = 'd1e2f3a4b5c6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE IF EXISTS expenses
        ADD COLUMN IF NOT EXISTS fuel_liters DOUBLE PRECISION,
        ADD COLUMN IF NOT EXISTS fuel_type VARCHAR(50) DEFAULT 'DIESEL',
        ADD COLUMN IF NOT EXISTS price_per_liter DOUBLE PRECISION,
        ADD COLUMN IF NOT EXISTS fuel_station VARCHAR(255),
        ADD COLUMN IF NOT EXISTS odometer DOUBLE PRECISION,
        ADD COLUMN IF NOT EXISTS expense_metadata JSONB;
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE IF EXISTS expenses
        DROP COLUMN IF EXISTS fuel_liters,
        DROP COLUMN IF EXISTS fuel_type,
        DROP COLUMN IF EXISTS price_per_liter,
        DROP COLUMN IF EXISTS fuel_station,
        DROP COLUMN IF EXISTS odometer,
        DROP COLUMN IF EXISTS expense_metadata;
    """)
