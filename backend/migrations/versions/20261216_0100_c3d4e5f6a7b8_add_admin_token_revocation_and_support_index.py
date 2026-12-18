"""Add DB-backed admin token revocation and missing support_tickets.company_id index.

Revision ID: c3d4e5f6a7b8
Revises: a6b7c8d9e0f1
Create Date: 2026-12-16 01:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, None] = "a6b7c8d9e0f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    admin_cols = {c["name"] for c in inspector.get_columns("admin_users")}
    if "tokens_valid_after" not in admin_cols:
        op.add_column(
            "admin_users",
            sa.Column("tokens_valid_after", sa.DateTime(timezone=True), nullable=True),
        )

    existing_tables = set(inspector.get_table_names())
    if "revoked_admin_tokens" not in existing_tables:
        op.create_table(
            "revoked_admin_tokens",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("jti", sa.String(length=128), nullable=False),
            sa.Column("admin_id", sa.Integer(), nullable=True),
            sa.Column(
                "revoked_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("CURRENT_TIMESTAMP"),
                nullable=False,
            ),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.ForeignKeyConstraint(["admin_id"], ["admin_users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_revoked_admin_tokens_jti", "revoked_admin_tokens", ["jti"], unique=True)
        op.create_index("ix_revoked_admin_tokens_admin_id", "revoked_admin_tokens", ["admin_id"], unique=False)
        op.create_index("ix_revoked_admin_tokens_expires_at", "revoked_admin_tokens", ["expires_at"], unique=False)

    support_indexes = {idx["name"] for idx in inspector.get_indexes("support_tickets")}
    if "ix_support_tickets_company_id" not in support_indexes:
        op.create_index(
            "ix_support_tickets_company_id",
            "support_tickets",
            ["company_id"],
            unique=False,
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    support_indexes = {idx["name"] for idx in inspector.get_indexes("support_tickets")}
    if "ix_support_tickets_company_id" in support_indexes:
        op.drop_index("ix_support_tickets_company_id", table_name="support_tickets")

    existing_tables = set(inspector.get_table_names())
    if "revoked_admin_tokens" in existing_tables:
        op.drop_index("ix_revoked_admin_tokens_expires_at", table_name="revoked_admin_tokens")
        op.drop_index("ix_revoked_admin_tokens_admin_id", table_name="revoked_admin_tokens")
        op.drop_index("ix_revoked_admin_tokens_jti", table_name="revoked_admin_tokens")
        op.drop_table("revoked_admin_tokens")

    admin_cols = {c["name"] for c in inspector.get_columns("admin_users")}
    if "tokens_valid_after" in admin_cols:
        op.drop_column("admin_users", "tokens_valid_after")
