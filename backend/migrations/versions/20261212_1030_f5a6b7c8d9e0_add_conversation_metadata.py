"""Add conversation_metadata JSON column to copilot_conversations

Revision ID: f5a6b7c8d9e0
Revises: e4f5a6b7c8d9
Create Date: 2026-12-12 10:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f5a6b7c8d9e0"
down_revision: Union[str, None] = "e4f5a6b7c8d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "copilot_conversations",
        sa.Column("conversation_metadata", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("copilot_conversations", "conversation_metadata")
