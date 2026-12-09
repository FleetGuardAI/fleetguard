"""Enable strict fail-closed PostgreSQL Row-Level Security across all tenant tables

Revision ID: a9b8c7d6e5f4
Revises: f2a3b4c5d6e7
Create Date: 2026-12-04 22:15:00.000000

"""
from typing import Optional, Sequence, Union

from alembic import context, op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a9b8c7d6e5f4"
down_revision: Union[str, None] = "f2a3b4c5d6e7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Direct company_id-scoped tenant tables (excludes bootstrap/auth tables:
# companies, users, auth_sessions, password_reset_tokens, fleet_invites,
# owner_pairing_tokens, otp_transactions, admin_*, alembic_version).
COMPANY_ID_TENANT_TABLES = [
    "assets",
    "breakdown_tickets",
    "company_intelligence_configs",
    "copilot_conversations",
    "document_expiry_alerts",
    "document_expiry_configs",
    "documents",
    "driver_advances",
    "driver_locations",
    "driver_qualifications",
    "drivers",
    "emergency_alerts",
    "expenses",
    "financial_ledger_entries",
    "fuel_transactions",
    "gps_provider_accounts",
    "location_alerts",
    "maintenance_audit_logs",
    "maintenance_records",
    "maintenance_schedules",
    "notifications",
    "operational_events",
    "payment_proof_documents",
    "payment_transactions",
    "payout_requests",
    "permit_entities",
    "proof_of_delivery",
    "reconciliation_records",
    "route_deviation_events",
    "route_versions",
    "spare_part_movements",
    "spare_parts",
    "support_tickets",
    "trip_start_selfies",
    "trips",
    "tyre_lifecycle_records",
    "tyres",
    "vehicle_inspections",
    "vehicle_locations",
    "vehicles",
    "vendors",
    "wallet_transactions",
]

# Tables scoped via vehicle_id FK without a direct company_id column.
VEHICLE_ID_TENANT_TABLES = [
    "fuel_states",
    "fuel_logs",
    "vehicle_current_locations",
]

# Auth / onboarding bootstrap tables that must remain readable before tenant context exists.
AUTH_BOOTSTRAP_TABLES = [
    "fleet_invites",
    "owner_pairing_tokens",
]

_TENANT_COMPANY_EXPR = (
    "(SELECT NULLIF(current_setting('app.current_company_id', true), '')::integer)"
)


def _get_pg_existing_tables() -> Optional[set[str]]:
    """Return existing table names in online mode, or None in --sql offline mode."""
    mig_ctx = op.get_context()
    if mig_ctx.dialect.name != "postgresql":
        return set()
    if context.is_offline_mode():
        return None
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return

    existing_tables = _get_pg_existing_tables()
    has_table = lambda t: existing_tables is None or t in existing_tables

    # Ensure auth/onboarding bootstrap tables are not fail-closed by earlier policies
    for table in AUTH_BOOTSTRAP_TABLES:
        if has_table(table):
            op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation_policy ON {table};")
            op.execute(f"DROP POLICY IF EXISTS tenant_isolation_{table} ON {table};")
            op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")

    # 1. company_id-scoped tenant tables
    for table in COMPANY_ID_TENANT_TABLES:
        if not has_table(table):
            continue
        op.execute(
            f"CREATE INDEX IF NOT EXISTS ix_{table}_company_id ON {table} (company_id);"
        )
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation_policy ON {table};")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation_{table} ON {table};")
        op.execute(f"""
            CREATE POLICY tenant_isolation_{table} ON {table}
            FOR ALL
            USING (company_id = {_TENANT_COMPANY_EXPR})
            WITH CHECK (company_id = {_TENANT_COMPANY_EXPR});
        """)

    # 2. vehicle_id-only tenant tables (scoped via vehicles.company_id)
    if has_table("vehicles"):
        for table in VEHICLE_ID_TENANT_TABLES:
            if not has_table(table):
                continue
            op.execute(
                f"CREATE INDEX IF NOT EXISTS ix_{table}_vehicle_id ON {table} (vehicle_id);"
            )
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
            op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
            op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation_policy ON {table};")
            op.execute(f"DROP POLICY IF EXISTS tenant_isolation_{table} ON {table};")
            op.execute(f"""
                CREATE POLICY tenant_isolation_{table} ON {table}
                FOR ALL
                USING (
                    EXISTS (
                        SELECT 1 FROM vehicles v
                        WHERE v.id = {table}.vehicle_id
                          AND v.company_id = {_TENANT_COMPANY_EXPR}
                    )
                )
                WITH CHECK (
                    EXISTS (
                        SELECT 1 FROM vehicles v
                        WHERE v.id = {table}.vehicle_id
                          AND v.company_id = {_TENANT_COMPANY_EXPR}
                    )
                );
            """)

    # 3. Child tenant tables scoped through parent FK
    if has_table("copilot_messages") and has_table("copilot_conversations"):
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_copilot_messages_conversation_id ON copilot_messages (conversation_id);"
        )
        op.execute("ALTER TABLE copilot_messages ENABLE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE copilot_messages FORCE ROW LEVEL SECURITY;")
        op.execute(
            "DROP POLICY IF EXISTS copilot_messages_tenant_isolation_policy ON copilot_messages;"
        )
        op.execute(
            "DROP POLICY IF EXISTS tenant_isolation_copilot_messages ON copilot_messages;"
        )
        op.execute(f"""
            CREATE POLICY tenant_isolation_copilot_messages ON copilot_messages
            FOR ALL
            USING (
                EXISTS (
                    SELECT 1 FROM copilot_conversations cc
                    WHERE cc.id = copilot_messages.conversation_id
                      AND cc.company_id = {_TENANT_COMPANY_EXPR}
                )
            )
            WITH CHECK (
                EXISTS (
                    SELECT 1 FROM copilot_conversations cc
                    WHERE cc.id = copilot_messages.conversation_id
                      AND cc.company_id = {_TENANT_COMPANY_EXPR}
                )
            );
        """)

    if has_table("evidence") and has_table("operational_events"):
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_evidence_event_id ON evidence (event_id);"
        )
        op.execute("ALTER TABLE evidence ENABLE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE evidence FORCE ROW LEVEL SECURITY;")
        op.execute("DROP POLICY IF EXISTS evidence_tenant_isolation_policy ON evidence;")
        op.execute("DROP POLICY IF EXISTS tenant_isolation_evidence ON evidence;")
        op.execute(f"""
            CREATE POLICY tenant_isolation_evidence ON evidence
            FOR ALL
            USING (
                EXISTS (
                    SELECT 1 FROM operational_events oe
                    WHERE oe.id = evidence.event_id
                      AND oe.company_id = {_TENANT_COMPANY_EXPR}
                )
            )
            WITH CHECK (
                EXISTS (
                    SELECT 1 FROM operational_events oe
                    WHERE oe.id = evidence.event_id
                      AND oe.company_id = {_TENANT_COMPANY_EXPR}
                )
            );
        """)

    if has_table("tickets") and has_table("drivers"):
        op.execute("ALTER TABLE tickets ENABLE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE tickets FORCE ROW LEVEL SECURITY;")
        op.execute("DROP POLICY IF EXISTS tickets_tenant_isolation_policy ON tickets;")
        op.execute("DROP POLICY IF EXISTS tenant_isolation_tickets ON tickets;")
        op.execute(f"""
            CREATE POLICY tenant_isolation_tickets ON tickets
            FOR ALL
            USING (
                EXISTS (
                    SELECT 1 FROM drivers d
                    WHERE d.id = tickets.driver_id
                      AND d.company_id = {_TENANT_COMPANY_EXPR}
                )
            )
            WITH CHECK (
                EXISTS (
                    SELECT 1 FROM drivers d
                    WHERE d.id = tickets.driver_id
                      AND d.company_id = {_TENANT_COMPANY_EXPR}
                )
            );
        """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return

    existing_tables = _get_pg_existing_tables()
    has_table = lambda t: existing_tables is None or t in existing_tables

    for table in ("tickets", "evidence", "copilot_messages"):
        if has_table(table):
            op.execute(f"DROP POLICY IF EXISTS tenant_isolation_{table} ON {table};")
            op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")

    for table in VEHICLE_ID_TENANT_TABLES:
        if has_table(table):
            op.execute(f"DROP POLICY IF EXISTS tenant_isolation_{table} ON {table};")
            op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")

    for table in COMPANY_ID_TENANT_TABLES:
        if has_table(table):
            op.execute(f"DROP POLICY IF EXISTS tenant_isolation_{table} ON {table};")
            op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")
