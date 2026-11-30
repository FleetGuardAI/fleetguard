"""add alert status and resolution columns to fuel_logs

Revision ID: f3a4b5c6d7e8
Revises: e2f3a4b5c6d7
Create Date: 2026-11-30 22:50:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f3a4b5c6d7e8'
down_revision: Union[str, None] = 'e2f3a4b5c6d7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE IF EXISTS fuel_logs
        ADD COLUMN IF NOT EXISTS alert_status VARCHAR(50) DEFAULT 'CRITICAL',
        ADD COLUMN IF NOT EXISTS resolution_notes TEXT,
        ADD COLUMN IF NOT EXISTS resolved_by VARCHAR(100),
        ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMP WITH TIME ZONE;
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE IF EXISTS fuel_logs
        DROP COLUMN IF EXISTS alert_status,
        DROP COLUMN IF EXISTS resolution_notes,
        DROP COLUMN IF EXISTS resolved_by,
        DROP COLUMN IF EXISTS resolved_at;
    """)
