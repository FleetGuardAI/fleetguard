"""Add enterprise IAM, RBAC roles, granular permissions, departments, invitations, sessions and audit logs.

Revision ID: g1a2b3c4d5e6
Revises: f7a8b9c0d1e2
Create Date: 2026-12-02 23:15:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "g1a2b3c4d5e6"
down_revision: Union[str, None] = "f7a8b9c0d1e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = set(inspector.get_table_names())

    if "departments" not in existing_tables:
        op.create_table(
            "departments",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(length=120), nullable=False),
            sa.Column("code", sa.String(length=60), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("company_id", "code", name="uq_departments_company_code"),
        )
        op.create_index("ix_departments_company_id", "departments", ["company_id"])

    if "rbac_permissions" not in existing_tables:
        op.create_table(
            "rbac_permissions",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("code", sa.String(length=100), nullable=False),
            sa.Column("module", sa.String(length=60), nullable=False),
            sa.Column("action", sa.String(length=40), nullable=False),
            sa.Column("label", sa.String(length=120), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("is_sensitive", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("code", name="uq_rbac_permissions_code"),
        )
        op.create_index("ix_rbac_permissions_code", "rbac_permissions", ["code"])
        op.create_index("ix_rbac_permissions_module", "rbac_permissions", ["module"])

    if "tenant_roles" not in existing_tables:
        op.create_table(
            "tenant_roles",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(length=120), nullable=False),
            sa.Column("code", sa.String(length=80), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("department_id", sa.Integer(), sa.ForeignKey("departments.id", ondelete="SET NULL"), nullable=True),
            sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("hierarchy_level", sa.Integer(), nullable=False, server_default="50"),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("company_id", "code", name="uq_tenant_roles_company_code"),
        )
        op.create_index("ix_tenant_roles_company_id", "tenant_roles", ["company_id"])

    if "tenant_role_permissions" not in existing_tables:
        op.create_table(
            "tenant_role_permissions",
            sa.Column("role_id", sa.Integer(), sa.ForeignKey("tenant_roles.id", ondelete="CASCADE"), nullable=False),
            sa.Column("permission_id", sa.Integer(), sa.ForeignKey("rbac_permissions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("granted_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("role_id", "permission_id"),
        )

    if "user_role_assignments" not in existing_tables:
        op.create_table(
            "user_role_assignments",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("role_id", sa.Integer(), sa.ForeignKey("tenant_roles.id", ondelete="CASCADE"), nullable=False),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("assigned_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "role_id", name="uq_user_role_assignments"),
        )
        op.create_index("ix_user_role_assignments_user_id", "user_role_assignments", ["user_id"])
        op.create_index("ix_user_role_assignments_role_id", "user_role_assignments", ["role_id"])

    if "user_permission_overrides" not in existing_tables:
        op.create_table(
            "user_permission_overrides",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("permission_id", sa.Integer(), sa.ForeignKey("rbac_permissions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("effect", sa.String(length=10), nullable=False),
            sa.Column("reason", sa.String(length=255), nullable=True),
            sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "permission_id", name="uq_user_permission_override"),
        )
        op.create_index("ix_user_permission_overrides_user_id", "user_permission_overrides", ["user_id"])

    if "user_invitations" not in existing_tables:
        op.create_table(
            "user_invitations",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("full_name", sa.String(length=255), nullable=False),
            sa.Column("email", sa.String(length=255), nullable=False),
            sa.Column("phone_number", sa.String(length=20), nullable=False),
            sa.Column("department_id", sa.Integer(), sa.ForeignKey("departments.id", ondelete="SET NULL"), nullable=True),
            sa.Column("role_id", sa.Integer(), sa.ForeignKey("tenant_roles.id", ondelete="SET NULL"), nullable=True),
            sa.Column("allowed_platforms", sa.JSON(), nullable=False),
            sa.Column("reporting_manager_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("account_start_date", sa.Date(), nullable=True),
            sa.Column("token_hash", sa.String(length=128), nullable=False),
            sa.Column("qr_token_hash", sa.String(length=128), nullable=True),
            sa.Column("qr_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("status", sa.String(length=30), nullable=False, server_default="PENDING"),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("invited_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("resend_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("token_hash", name="uq_user_invitations_token_hash"),
        )
        op.create_index("ix_user_invitations_company_id", "user_invitations", ["company_id"])
        op.create_index("ix_user_invitations_status", "user_invitations", ["status"])

    if "iam_audit_logs" not in existing_tables:
        op.create_table(
            "iam_audit_logs",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
            sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("actor_email", sa.String(length=255), nullable=True),
            sa.Column("target_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("action", sa.String(length=100), nullable=False),
            sa.Column("resource_type", sa.String(length=80), nullable=False),
            sa.Column("resource_id", sa.String(length=80), nullable=True),
            sa.Column("previous_value", sa.JSON(), nullable=True),
            sa.Column("new_value", sa.JSON(), nullable=True),
            sa.Column("ip_address", sa.String(length=64), nullable=True),
            sa.Column("user_agent", sa.String(length=255), nullable=True),
            sa.Column("result", sa.String(length=20), nullable=False, server_default="SUCCESS"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_iam_audit_logs_company_id", "iam_audit_logs", ["company_id"])
        op.create_index("ix_iam_audit_logs_action", "iam_audit_logs", ["action"])

    # Patch users columns idempotently
    user_cols = {c["name"] for c in inspector.get_columns("users")} if "users" in existing_tables else set()
    user_additions = [
        ("fcm_token", sa.Column("fcm_token", sa.String(length=500), nullable=True)),
        ("user_type", sa.Column("user_type", sa.String(length=30), nullable=False, server_default="COMPANY_OWNER")),
        ("department_id", sa.Column("department_id", sa.Integer(), nullable=True)),
        ("primary_role_id", sa.Column("primary_role_id", sa.Integer(), nullable=True)),
        ("allowed_platforms", sa.Column("allowed_platforms", sa.JSON(), nullable=True)),
        ("account_status", sa.Column("account_status", sa.String(length=30), nullable=False, server_default="ACTIVE")),
        ("reporting_manager_id", sa.Column("reporting_manager_id", sa.Integer(), nullable=True)),
        ("account_start_date", sa.Column("account_start_date", sa.Date(), nullable=True)),
        ("invited_by", sa.Column("invited_by", sa.Integer(), nullable=True)),
        ("last_login", sa.Column("last_login", sa.DateTime(timezone=True), nullable=True)),
        ("failed_login_attempts", sa.Column("failed_login_attempts", sa.Integer(), nullable=False, server_default="0")),
        ("locked_until", sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True)),
    ]
    for col_name, col_def in user_additions:
        if col_name not in user_cols:
            op.add_column("users", col_def)

    # Backfill existing user classifications cleanly without elevating privileges
    if "users" in existing_tables:
        op.execute(sa.text("""
            UPDATE users
            SET user_type = CASE
                WHEN role = 'DRIVER' THEN 'DRIVER'
                WHEN role IN ('COMPANY_ADMIN', 'ADMIN') THEN 'COMPANY_OWNER'
                WHEN role = 'SUPER_ADMIN' THEN 'PLATFORM_ADMIN'
                ELSE 'COMPANY_EMPLOYEE'
            END,
            account_status = CASE
                WHEN is_active = FALSE THEN 'INACTIVE'
                ELSE 'ACTIVE'
            END
        """))

    sess_cols = {c["name"] for c in inspector.get_columns("auth_sessions")} if "auth_sessions" in existing_tables else set()
    for col_name, col_def in [
        ("platform", sa.Column("platform", sa.String(length=30), nullable=True)),
        ("ip_address", sa.Column("ip_address", sa.String(length=64), nullable=True)),
        ("user_agent", sa.Column("user_agent", sa.String(length=255), nullable=True)),
    ]:
        if col_name not in sess_cols:
            op.add_column("auth_sessions", col_def)


def downgrade() -> None:
    for tbl in (
        "iam_audit_logs",
        "user_invitations",
        "user_permission_overrides",
        "user_role_assignments",
        "tenant_role_permissions",
        "tenant_roles",
        "rbac_permissions",
        "departments",
    ):
        op.drop_table(tbl)
