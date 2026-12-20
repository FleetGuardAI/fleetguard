"""Upgrade Admin Portal to strictly two roles (SUPER_ADMIN, EMPLOYEE), DB-backed RBAC permissions, invitation tokens, and rich audit log fields.

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-21 01:30:00.000000
"""

from __future__ import annotations

import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _add_col_if_missing(table_name: str, existing_cols: set[str], column: sa.Column) -> None:
    if column.name not in existing_cols:
        op.add_column(table_name, column)


def _create_idx_if_missing(
    table_name: str,
    existing_idxs: set[str],
    idx_name: str,
    cols: list[str],
    unique: bool = False,
) -> None:
    if idx_name not in existing_idxs:
        op.create_index(idx_name, table_name, cols, unique=unique)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    is_sqlite = bind.dialect.name == "sqlite"

    # 1. Extend admin_users cleanly
    if "admin_users" in tables:
        admin_cols = {c["name"] for c in inspector.get_columns("admin_users")}
        _add_col_if_missing(
            "admin_users",
            admin_cols,
            sa.Column("account_status", sa.String(length=30), nullable=False, server_default="ACTIVE"),
        )
        _add_col_if_missing(
            "admin_users",
            admin_cols,
            sa.Column("notes", sa.Text(), nullable=True),
        )
        admin_idxs = {i["name"] for i in inspector.get_indexes("admin_users")}
        _create_idx_if_missing("admin_users", admin_idxs, "ix_admin_users_account_status", ["account_status"])
        # Preserve inactive accounts accurately
        bind.execute(
            sa.text(
                "UPDATE admin_users SET account_status = 'INACTIVE' WHERE is_active = "
                + ("0" if is_sqlite else "false")
                + " AND account_status = 'ACTIVE'"
            )
        )

    # 2. Extend admin_audit_logs with event_id, actor snapshots, user_agent, status, and indexes
    if "admin_audit_logs" in tables:
        audit_cols = {c["name"] for c in inspector.get_columns("admin_audit_logs")}
        _add_col_if_missing(
            "admin_audit_logs",
            audit_cols,
            sa.Column("event_id", sa.String(length=64), nullable=True),
        )
        _add_col_if_missing(
            "admin_audit_logs",
            audit_cols,
            sa.Column("actor_name", sa.String(length=255), nullable=True),
        )
        _add_col_if_missing(
            "admin_audit_logs",
            audit_cols,
            sa.Column("actor_email", sa.String(length=255), nullable=True),
        )
        _add_col_if_missing(
            "admin_audit_logs",
            audit_cols,
            sa.Column("actor_role", sa.String(length=50), nullable=True),
        )
        _add_col_if_missing(
            "admin_audit_logs",
            audit_cols,
            sa.Column("user_agent", sa.String(length=512), nullable=True),
        )
        _add_col_if_missing(
            "admin_audit_logs",
            audit_cols,
            sa.Column("status", sa.String(length=20), nullable=False, server_default="SUCCESS"),
        )

        # Backfill event_id & actor snapshot safely for existing rows
        existing_logs = bind.execute(
            sa.text("SELECT id, admin_id, event_id FROM admin_audit_logs")
        ).fetchall()
        admin_lookup: dict[int, tuple[str, str, str]] = {}
        if "admin_users" in tables and "admin_roles" in tables:
            admin_rows = bind.execute(
                sa.text(
                    "SELECT au.id, au.full_name, au.email, ar.name "
                    "FROM admin_users au JOIN admin_roles ar ON ar.id = au.role_id"
                )
            ).fetchall()
            admin_lookup = {int(r[0]): (r[1], r[2], str(r[3])) for r in admin_rows}

        for row in existing_logs:
            log_id = int(row[0])
            aid = row[1]
            ev_id = row[2] or uuid.uuid4().hex
            snap = admin_lookup.get(int(aid)) if aid is not None else None
            bind.execute(
                sa.text(
                    "UPDATE admin_audit_logs "
                    "SET event_id = :ev_id, "
                    "actor_name = COALESCE(actor_name, :aname), "
                    "actor_email = COALESCE(actor_email, :aemail), "
                    "actor_role = COALESCE(actor_role, :arole) "
                    "WHERE id = :log_id"
                ),
                {
                    "ev_id": ev_id,
                    "aname": snap[0] if snap else None,
                    "aemail": snap[1] if snap else None,
                    "arole": snap[2] if snap else None,
                    "log_id": log_id,
                },
            )

        if not is_sqlite:
            op.alter_column("admin_audit_logs", "event_id", nullable=False, existing_type=sa.String(length=64))

        audit_idxs = {i["name"] for i in inspector.get_indexes("admin_audit_logs")}
        _create_idx_if_missing("admin_audit_logs", audit_idxs, "ix_admin_audit_logs_event_id", ["event_id"], unique=True)
        _create_idx_if_missing("admin_audit_logs", audit_idxs, "ix_admin_audit_logs_created_at", ["created_at"])
        _create_idx_if_missing("admin_audit_logs", audit_idxs, "ix_admin_audit_logs_admin_created", ["admin_id", "created_at"])
        _create_idx_if_missing("admin_audit_logs", audit_idxs, "ix_admin_audit_logs_action_created", ["action", "created_at"])
        _create_idx_if_missing("admin_audit_logs", audit_idxs, "ix_admin_audit_logs_status_created", ["status", "created_at"])
        _create_idx_if_missing("admin_audit_logs", audit_idxs, "ix_admin_audit_logs_resource", ["resource_type", "resource_id"])

    # 3. Create admin_invitations table
    if "admin_invitations" not in tables:
        op.create_table(
            "admin_invitations",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("admin_user_id", sa.Integer(), sa.ForeignKey("admin_users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("email", sa.String(length=255), nullable=False),
            sa.Column("invitation_type", sa.String(length=30), nullable=False, server_default="ACTIVATION"),
            sa.Column("token_hash", sa.String(length=128), nullable=False, unique=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("delivery_status", sa.String(length=30), nullable=False, server_default="NOT_CONFIGURED"),
            sa.Column("delivery_error", sa.Text(), nullable=True),
            sa.Column("created_by_admin_id", sa.Integer(), sa.ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
        op.create_index("ix_admin_invitations_admin_user_id", "admin_invitations", ["admin_user_id"])
        op.create_index("ix_admin_invitations_email", "admin_invitations", ["email"])
        op.create_index("ix_admin_invitations_token_hash", "admin_invitations", ["token_hash"], unique=True)
        op.create_index("ix_admin_invitations_expires_at", "admin_invitations", ["expires_at"])

    # 4. Enforce strictly TWO admin roles (SUPER_ADMIN, EMPLOYEE) & seed permissions
    if "admin_roles" in tables:
        roles_rows = bind.execute(sa.text("SELECT id, name FROM admin_roles")).fetchall()
        role_by_name = {str(r[1]).upper(): int(r[0]) for r in roles_rows}

        if "SUPER_ADMIN" not in role_by_name:
            bind.execute(
                sa.text("INSERT INTO admin_roles (name, description) VALUES (:n, :d)"),
                {"n": "SUPER_ADMIN", "d": "Full platform administration, security, user management, and audit access"},
            )
            sa_row = bind.execute(sa.text("SELECT id FROM admin_roles WHERE name = 'SUPER_ADMIN' LIMIT 1")).fetchone()
            role_by_name["SUPER_ADMIN"] = int(sa_row[0])

        if "EMPLOYEE" not in role_by_name:
            bind.execute(
                sa.text("INSERT INTO admin_roles (name, description) VALUES (:n, :d)"),
                {"n": "EMPLOYEE", "d": "Scoped operational team member"},
            )
            emp_row = bind.execute(sa.text("SELECT id FROM admin_roles WHERE name = 'EMPLOYEE' LIMIT 1")).fetchone()
            role_by_name["EMPLOYEE"] = int(emp_row[0])

        emp_id = role_by_name["EMPLOYEE"]
        deprecated_ids = [rid for rname, rid in role_by_name.items() if rname not in ("SUPER_ADMIN", "EMPLOYEE")]
        if deprecated_ids and "admin_users" in tables:
            for did in deprecated_ids:
                bind.execute(
                    sa.text("UPDATE admin_users SET role_id = :emp_id WHERE role_id = :did"),
                    {"emp_id": emp_id, "did": did},
                )
                if "admin_role_permissions" in tables:
                    bind.execute(
                        sa.text("DELETE FROM admin_role_permissions WHERE role_id = :did"),
                        {"did": did},
                    )
                bind.execute(sa.text("DELETE FROM admin_roles WHERE id = :did"), {"did": did})

        if "admin_permissions" in tables and "admin_role_permissions" in tables:
            from services.admin_rbac import ADMIN_PERMISSION_DEFINITIONS, EMPLOYEE_PERMISSIONS

            existing_p = {
                str(r[1]): int(r[0])
                for r in bind.execute(sa.text("SELECT id, name FROM admin_permissions")).fetchall()
            }
            for pname, pdesc in ADMIN_PERMISSION_DEFINITIONS.items():
                if pname not in existing_p:
                    bind.execute(
                        sa.text("INSERT INTO admin_permissions (name, description) VALUES (:n, :d)"),
                        {"n": pname, "d": pdesc},
                    )
                    prow = bind.execute(
                        sa.text("SELECT id FROM admin_permissions WHERE name = :n LIMIT 1"),
                        {"n": pname},
                    ).fetchone()
                    existing_p[pname] = int(prow[0])

            emp_linked = {
                int(r[0])
                for r in bind.execute(
                    sa.text("SELECT permission_id FROM admin_role_permissions WHERE role_id = :rid"),
                    {"rid": emp_id},
                ).fetchall()
            }
            for pname in EMPLOYEE_PERMISSIONS:
                pid = existing_p[pname]
                if pid not in emp_linked:
                    bind.execute(
                        sa.text("INSERT INTO admin_role_permissions (role_id, permission_id) VALUES (:rid, :pid)"),
                        {"rid": emp_id, "pid": pid},
                    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "admin_invitations" in tables:
        op.drop_table("admin_invitations")

    if "admin_audit_logs" in tables:
        audit_idxs = {i["name"] for i in inspector.get_indexes("admin_audit_logs")}
        for idx_name in (
            "ix_admin_audit_logs_resource",
            "ix_admin_audit_logs_status_created",
            "ix_admin_audit_logs_action_created",
            "ix_admin_audit_logs_admin_created",
            "ix_admin_audit_logs_created_at",
            "ix_admin_audit_logs_event_id",
        ):
            if idx_name in audit_idxs:
                op.drop_index(idx_name, table_name="admin_audit_logs")
        audit_cols = {c["name"] for c in inspector.get_columns("admin_audit_logs")}
        for col in ("status", "user_agent", "actor_role", "actor_email", "actor_name", "event_id"):
            if col in audit_cols:
                op.drop_column("admin_audit_logs", col)

    if "admin_users" in tables:
        admin_idxs = {i["name"] for i in inspector.get_indexes("admin_users")}
        if "ix_admin_users_account_status" in admin_idxs:
            op.drop_index("ix_admin_users_account_status", table_name="admin_users")
        admin_cols = {c["name"] for c in inspector.get_columns("admin_users")}
        for col in ("notes", "account_status"):
            if col in admin_cols:
                op.drop_column("admin_users", col)
