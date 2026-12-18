# The Vahan (FleetGuard) — System Architecture

## 1. Platform Overview

The Vahan (FleetGuard TMS) is a multi-tenant fleet operations, logistics dispatch, telematics, compliance, and financial management platform organized as a monorepo:

- **`backend/`**: FastAPI + async SQLAlchemy (`2.0.36`) + PostgreSQL (Supabase) + Alembic API server and event-driven processing pipelines.
- **`frontend/`**: React 18 + Vite + Tailwind CSS Owner & Fleet Operations Web Dashboard (deployed to Vercel; proxies `/api/*` and `/v1/*` via `vercel.json`).
- **`admin-frontend/`**: React 19 + TypeScript + Vite Super Admin / Support Ops Web Console (`admin_users` identity domain).
- **`owner_app/`**: Flutter Owner Command Center mobile app (Riverpod + Dio + `flutter_secure_storage` + WebSocket live updates).
- **`driver_app/`**: Flutter Driver mobile app (onboarding, OTP authentication, trip lifecycle, live/background GPS telemetry, POD/receipt uploads, offline queue sync).

---

## 2. Backend Layered Architecture (`backend/`)

1. **Application Entry & Middleware (`backend/main.py`)**:
   - FastAPI lifespan initializes structured request-ID logging, outbox/event subscribers (when enabled), and startup hooks.
   - Middleware stack: `CORSMiddleware`, CSRF origin/token protection (`csrf_protection_middleware`), `request_id_logging_middleware`, `SecurityHeadersMiddleware`, and `SlowAPIMiddleware` rate limiting.
2. **Routers (`backend/routers/`)**:
   - HTTP/WebSocket interfaces split across tenant operations (`auth`, `iam_domain`, `driver_domain`, `vehicle_domain`, `trip_domain`, `maintenance_domain`, `tyre_domain`, `asset_domain`, `expense_domain`, `payment_domain`, `fuel`, `fuel_domain`, `documents`, `operational_events`, `evidence`, `analytics`, `copilot`, `route_intelligence`, `location`, `location_tracking`, `telematics`, `support`, `tickets`, `notifications`, `fleet_invite`, `owner_dashboard`, `owner_emergency`, `dashboard`), Driver App endpoints (`driver_mobile`, `driver_trips`, `driver_expenses`, `driver_inspection`, `driver_pod`, `driver_emergency`, `driver_wallet`, `ws_driver`), and Super Admin portal (`admin_auth`, `admin_support`, `admin_dashboard`, `admin_documents`, `admin_audit`, `admin_passwords`).
3. **Services & Repositories (`backend/services/`, `backend/repositories/`)**:
   - Domain rules, Unit of Work (`infrastructure/uow.py`), auth & IAM (`auth_service.py`, `iam_service.py`, `admin_auth_service.py`), storage (`file_upload_service.py`), telematics (`hardware_service.py`, `traccar_service.py`), OTP (`otp_service.py`), routing (`services/routing/`), Copilot & Intelligence (`copilot_tools.py`, `fleet_intelligence_engine.py`, `trip_intelligence_service.py`).
4. **Database & Tenant Isolation (`backend/database.py`, `backend/models/`)**:
   - Async SQLAlchemy (`asyncpg` in production against Supabase transaction pooler port `6543`, `aiosqlite` in automated test suites).
   - Multi-tenant boundary enforced in application queries (`company_id == current_user.company_id`) AND PostgreSQL Row-Level Security (`app.current_company_id`, `app.is_super_admin` transaction-local settings via `set_tenant_context`).
   - User sessions tracked in PostgreSQL `auth_sessions`; Super Admin token revocations persisted in PostgreSQL `revoked_admin_tokens` and `admin_users.tokens_valid_after`.

---

## 3. Authentication & Identity Separation

- **Tenant Users (`users` table)**: Authenticated via `JWT_SECRET_KEY` (`SECRET_KEY` setting), bound to `auth_sessions` (`session_jti`, `revoked_at`, `expires_at`), supporting email/mobile password login, OTP login (`OTPTransaction`), Owner QR pairing (`OwnerPairingToken`), and granular IAM RBAC (`rbac_permissions`, `tenant_roles`, `user_role_assignments`, `user_permission_overrides`).
- **Platform Administrators (`admin_users` table)**: Authenticated via separate `ADMIN_JWT_SECRET` (`token_type == "admin_access"`), checked against `revoked_admin_tokens` and `admin_users.tokens_valid_after`, authorized via `admin_roles` & `admin_permissions` (`admin_auth_service.py`).

---

## 4. Real-Time & Offline Flows

- **WebSockets (`routers/ws_driver.py`)**: `/api/v1/ws/driver/{driver_id}` and `/api/v1/ws/fleet/{company_id}` authenticate via short-lived DB sessions that close immediately before entering the persistent message loop.
- **Offline Sync (`driver_app`)**: GPS batches (`/api/v1/driver-app/location/batch`), trip actions, and expense receipts support idempotent client event IDs / sequences (`DriverLocation`) for reconnect replay.
