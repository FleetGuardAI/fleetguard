"""add operational_event_id FK to expenses and fuel_transactions

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
Create Date: 2026-12-04 17:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID as PG_UUID


# revision identifiers, used by Alembic.
revision: str = 'f2a3b4c5d6e7'
down_revision: Union[str, None] = 'e1f2a3b4c5d6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'expenses',
        sa.Column(
            'operational_event_id',
            PG_UUID(as_uuid=True),
            nullable=True,
            comment='Link to originating or approving OperationalEvent in OES',
        ),
    )
    op.create_foreign_key(
        'fk_expenses_operational_event_id',
        'expenses',
        'operational_events',
        ['operational_event_id'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_index(
        'ix_expenses_operational_event_id',
        'expenses',
        ['operational_event_id'],
        unique=False,
    )

    op.add_column(
        'fuel_transactions',
        sa.Column(
            'operational_event_id',
            PG_UUID(as_uuid=True),
            nullable=True,
            comment='Link to originating OperationalEvent in OES',
        ),
    )
    op.create_foreign_key(
        'fk_fuel_transactions_operational_event_id',
        'fuel_transactions',
        'operational_events',
        ['operational_event_id'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_index(
        'ix_fuel_transactions_operational_event_id',
        'fuel_transactions',
        ['operational_event_id'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index('ix_fuel_transactions_operational_event_id', table_name='fuel_transactions')
    op.drop_constraint('fk_fuel_transactions_operational_event_id', 'fuel_transactions', type_='foreignkey')
    op.drop_column('fuel_transactions', 'operational_event_id')

    op.drop_index('ix_expenses_operational_event_id', table_name='expenses')
    op.drop_constraint('fk_expenses_operational_event_id', 'expenses', type_='foreignkey')
    op.drop_column('expenses', 'operational_event_id')
