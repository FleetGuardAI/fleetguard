# The Vahan — Database Schema & Migration Overview

**Database Engine:** PostgreSQL (Supabase) in production; SQLite (`aiosqlite`) with JSONB compiler shim in automated unit/API tests.  
**Migration Tool:** Alembic (`backend/migrations/`), **`81` migration scripts** (`80` historical + `20261216_0100_c3d4e5f6a7b8`), single head: **`c3d4e5f6a7b8`**.

---

## 1. Schema Domain Summary (`90` ORM Tables)

| Domain | ORM Tables (`__tablename__`) |
|---|---|
| **Multi-Tenancy, Users & IAM** | `companies`, `company_intelligence_configs`, `users`, `auth_sessions`, `otp_transactions`, `password_reset_tokens`, `owner_pairing_tokens`, `departments`, `rbac_permissions`, `tenant_roles`, `tenant_role_permissions`, `user_role_assignments`, `user_permission_overrides`, `user_invitations`, `iam_audit_logs`, `audit_security_alerts`, `audit_retention_policies` |
| **Fleet Core (Vehicles, Drivers, Trips)** | `vehicles`, `drivers`, `driver_qualifications`, `driver_fleet_transfers`, `fleet_invites`, `trips`, `route_versions`, `route_deviation_events`, `trip_start_selfies`, `proof_of_delivery`, `vehicle_inspections` |
| **GPS Tracking & Hardware Telematics** | `driver_locations`, `vehicle_locations`, `vehicle_current_locations`, `location_alerts`, `assets`, `asset_history_records`, `gps_provider_accounts` |
| **Expenses, Payments & Fuel** | `expenses`, `tickets`, `vendors`, `payout_requests`, `driver_advances`, `payment_transactions`, `payment_proof_documents`, `reconciliation_records`, `financial_ledger_entries`, `wallet_transactions`, `fuel_logs`, `fuel_states`, `fuel_transactions` |
| **Maintenance & Tyres** | `maintenance_records`, `maintenance_tasks`, `maintenance_parts`, `maintenance_labour`, `maintenance_documents`, `maintenance_schedules`, `maintenance_audit_logs`, `spare_parts`, `spare_part_movements`, `breakdown_tickets`, `tyres`, `tyre_lifecycle_records` |
| **Documents & Permits** | `documents`, `document_expiry_configs`, `document_expiry_alerts`, `permit_entities` |
| **Events, Outbox & Intelligence** | `operational_events`, `evidence`, `processing_records`, `processed_events`, `outbox_events`, `derived_fuel_metrics`, `entity_baselines`, `fuel_anomalies`, `fuel_financial_impacts`, `fuel_root_cause_analyses`, `fuel_root_cause_evidence`, `intelligence_conditions`, `copilot_conversations`, `copilot_messages`, `finding_resolutions` |
| **Analytics, Notifications & Support** | `saved_report_configs`, `scheduled_reports`, `generated_reports`, `report_delivery_logs`, `notifications`, `emergency_alerts`, `support_tickets`, `support_ticket_messages`, `support_ticket_attachments`, `admin_password_reset_requests` |
| **Platform Super Admin** | `admin_roles`, `admin_permissions`, `admin_role_permissions`, `admin_users`, `admin_audit_logs`, `admin_notifications`, `revoked_admin_tokens` |

---

## 2. Key Schema & Migration Changes Implemented During Hardening

1. **`20261216_0100_c3d4e5f6a7b8_add_admin_token_revocation_and_support_index.py`** (`down_revision = "b1c2d3e4f5a6"`):
   - Adds nullable `admin_users.tokens_valid_after` (`DateTime(timezone=True)`) for DB-backed bulk session invalidation.
   - Creates `revoked_admin_tokens` (`id`, unique indexed `jti`, `admin_id` FK `ON DELETE CASCADE`, `revoked_at`, indexed `expires_at`).
   - Adds missing index `ix_support_tickets_company_id` on `support_tickets(company_id)`.
2. **`backend/migrations/env.py` Dialect Guard**:
   - Asyncpg-only `connect_args` (`statement_cache_size`, `prepared_statement_name_func`) and `SET statement_timeout = 0` now execute only when `sqlalchemy.url` targets `postgresql`.
   - *Note:* Early historical migrations (`000_legacy_base.py`, `20260820_1806_c2557519ddca_fix_ticket_enums.py`) still contain PostgreSQL-specific `CREATE TYPE`/`ALTER TYPE` SQL and must be upgraded against PostgreSQL (verified in CI by `.github/workflows/backend-migrations.yml`).

---

## 3. Financial Precision & Runtime Patching Observations

- `payment_domain.py` financial tables (`vendors`, `payment_transactions`, `payout_requests`, `driver_advances`, `reconciliation_records`, `financial_ledger_entries`) use fixed-point `NUMERIC(14, 2)` precision.
- **Technical Debt Recorded:** 16 tables in older modules (e.g., `expenses`, `tickets`, `trips`, `fuel_logs`, `maintenance_records`, `spare_parts`) still define cost/amount fields using binary `Float`. Migrating these columns requires an online lock-safe `ALTER COLUMN ... TYPE NUMERIC(14, 2)` rollout on PostgreSQL and is documented in `docs/KNOWN_LIMITATIONS.md`.
- `backend/infrastructure/database_patcher.py` (`apply_schema_patches`) executes runtime DDL checks on PostgreSQL startup (`backend/main.py`).
