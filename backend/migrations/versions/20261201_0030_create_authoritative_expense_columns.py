"""add authoritative expense lifecycle columns

Revision ID: a7b8c9d0e1f2
Revises: f3a4b5c6d7e8
Create Date: 2026-12-01 00:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'a7b8c9d0e1f2'
down_revision: Union[str, None] = 'f3a4b5c6d7e8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE IF EXISTS expenses
        ADD COLUMN IF NOT EXISTS title VARCHAR(255),
        ADD COLUMN IF NOT EXISTS approved_amount DOUBLE PRECISION,
        ADD COLUMN IF NOT EXISTS payment_status VARCHAR(50) DEFAULT 'UNPAID',
        ADD COLUMN IF NOT EXISTS verification_status VARCHAR(50) DEFAULT 'UNVERIFIED',
        ADD COLUMN IF NOT EXISTS submitted_by VARCHAR(255),
        ADD COLUMN IF NOT EXISTS reviewer_notes TEXT,
        ADD COLUMN IF NOT EXISTS payment_reference VARCHAR(255),
        ADD COLUMN IF NOT EXISTS paid_at TIMESTAMP WITH TIME ZONE,
        ADD COLUMN IF NOT EXISTS paid_by VARCHAR(255),
        ADD COLUMN IF NOT EXISTS ocr_data JSONB;
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE IF EXISTS expenses
        DROP COLUMN IF EXISTS title,
        DROP COLUMN IF EXISTS approved_amount,
        DROP COLUMN IF EXISTS payment_status,
        DROP COLUMN IF EXISTS verification_status,
        DROP COLUMN IF EXISTS submitted_by,
        DROP COLUMN IF EXISTS reviewer_notes,
        DROP COLUMN IF EXISTS payment_reference,
        DROP COLUMN IF EXISTS paid_at,
        DROP COLUMN IF EXISTS paid_by,
        DROP COLUMN IF EXISTS ocr_data;
    """)
