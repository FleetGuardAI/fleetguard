"""create permit_entities table and document entity associations

Revision ID: d1e2f3a4b5c6
Revises: c91c576a9bba
Create Date: 2026-11-30 21:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd1e2f3a4b5c6'
down_revision: Union[str, None] = 'a2b3c4d5e6f7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Notice: create permit_entities table and index as separate statements for asyncpg prepared statement compatibility
    op.execute("""
        CREATE TABLE IF NOT EXISTS permit_entities (
            id SERIAL PRIMARY KEY,
            company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
            name VARCHAR(255) NOT NULL,
            entity_type VARCHAR(100) NOT NULL DEFAULT 'Company',
            registration_number VARCHAR(100),
            description VARCHAR(500),
            contact_person VARCHAR(255),
            contact_number VARCHAR(50),
            address VARCHAR(500),
            expiry_date VARCHAR(50),
            status VARCHAR(50) NOT NULL DEFAULT 'ACTIVE',
            created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_permit_entities_company_id ON permit_entities(company_id);")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS permit_entities CASCADE;")
