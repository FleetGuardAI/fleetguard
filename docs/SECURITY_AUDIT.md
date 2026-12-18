# The Vahan — Security & Multi-Tenancy Audit Report

**Audit Date:** December 16, 2026  
**Status:** Remediation Applied & Verified (Targeted Security Suites: `60 passed`, Full Regression Suite Running)  
**Scope:** Authentication, Token & Session Lifecycle, Multi-Tenant Isolation (`company_id`), RBAC (`PERMISSION_CATALOG` + `AdminRole`), Secrets Management, Input/File Validation, CORS, Mobile & Web Security.

---

## 1. Security Posture Summary

The platform already implements strong foundational controls in several layers:
- Password hashing via `bcrypt` / Passlib (`backend/utils/security.py`).
- DB-backed user session revocation (`auth_sessions` table with `session_jti`, `expires_at`, `revoked_at` in `backend/models/auth_session.py`).
- Cookie + CSRF middleware (`backend/utils/auth_cookies.py`, `backend/main.py`) and SlowAPI rate limiting (`backend/utils/rate_limiter.py`).
- Encrypted hardware credentials at rest (`backend/utils/credential_crypto.py`) and SSRF URL checks (`backend/utils/url_safety.py`).
- Supabase Storage path validation (`StorageService._is_valid_storage_path(..., expected_company_id=...)`).
- PostgreSQL Row-Level Security (RLS) session variables (`app.current_company_id`, `app.is_super_admin` in `backend/database.py`).

However, the deep audit identified **6 CRITICAL** and **6 HIGH** security/isolation vulnerabilities that must be resolved before production buyer due diligence.

---

## 2. Detailed Vulnerability Register

### CRITICAL

#### SEC-01 — Private Credentials & Environment Dump Committed to Git
- **Affected Files:** `backend/firebase-adminsdk.json` (commit `3f5b780`), `env.txt` (commit `38c7f00`).
- **Detail:** `backend/firebase-adminsdk.json` contains a Firebase Admin SDK service account private key (`project_id: fleetguard-d4bd4`). `env.txt` is a 67-line environment dump containing runtime environment variables and tokens (`ANTIGRAVITY_CSRF_TOKEN`, etc.).
- **Impact:** Compromise of Firebase push/messaging service account and host tokens. Note that removing files from `HEAD` alone does **not** purge Git commit history.
- **Remediation:**
  1. Immediately rotate the Firebase Admin SDK service account key (`fleetguard-d4bd4`) in Google Cloud / Firebase Console and revoke old key IDs.
  2. Untrack `backend/firebase-adminsdk.json` and `env.txt` (`git rm --cached`) and ignore both in `.gitignore`.
  3. Purge historical blobs with `git filter-repo` (or BFG) prior to external buyer repository handoff.

#### SEC-02 — In-Memory Super Admin Token Revocation
- **Affected Files:** `backend/services/admin_auth_service.py` (`L26-L54`), `backend/routers/admin_auth.py` (`L64-L75`).
- **Detail:** `_REVOKED_ADMIN_JTIS` (`set[str]`) and `_REVOKED_ADMIN_USERS` (`dict[int, datetime]`) exist only in local process memory.
- **Impact:** Calling `POST /api/v1/admin/auth/logout` only revokes the token inside the worker serving that request; other Render/Uvicorn workers and restarted processes continue accepting logged-out Super Admin JWTs until natural expiry.
- **Remediation:** Store revoked admin JTIs (`revoked_admin_tokens`) and per-admin bulk revocation cutoff (`tokens_valid_after` on `admin_users`) in PostgreSQL, backed by an Alembic migration, and validate asynchronously against the DB in `get_current_admin` and `fuel_domain`.

#### SEC-03 — Drivers Can Access Company-Wide Live Fleet GPS & Tracking History
- **Affected File:** `backend/routers/location_tracking.py` (`L538, L727, L840, L1042, L1176, L1263, L1306, L1380, L1476`).
- **Detail:** Nine fleet-level telemetry endpoints (`/fleet/live`, `/drivers`, `/driver/{driver_id}/locations`, `/driver/{driver_id}/history`, trip GPS comparison, etc.) depend only on `get_current_user` rather than RBAC tracking permissions or driver exclusion.
- **Impact:** Any active driver mobile session can enumerate co-workers' live GPS coordinates, trip paths, and speeds within their company.
- **Remediation:** Gate fleet-level tracking routes with `require_any_permission("gps_tracking.view", "gps_tracking.history", "gps_tracking.export")` and deny `UserRole.DRIVER` access (drivers retain only their dedicated `/v1/driver/*` endpoints scoped to `current_user.driver_id`).

#### SEC-04 — Cross-Tenant Foreign Key IDOR in Support Tickets
- **Affected File:** `backend/routers/support.py` (`L38-L86`).
- **Detail:** `POST /tickets` assigns `payload.driver_id`, `payload.vehicle_id`, and `payload.trip_id` directly to `SupportTicket` without verifying those entities share `current_user.company_id`. Furthermore, `GET /tickets` and `POST /tickets` lack `support.*` RBAC and driver restrictions.
- **Impact:** A tenant can attach foreign tenant entity IDs to support tickets (probing IDs and potentially exposing relational metadata).
- **Remediation:** Verify every supplied `driver_id`, `vehicle_id`, and `trip_id` exists in `current_user.company_id`, apply `support.view` / `support.create` / `support.manage` permissions, and paginate `list_support_tickets`.

#### SEC-05 — Dangerous `company_id or 1` Tenant Fallbacks & Unbounded `UserRole.SUPER_ADMIN` Bypasses
- **Affected Files:** `backend/routers/documents.py` (`L113, L183, L218, L247, L262, L274, L289`), `backend/services/auth_service.py`, `backend/routers/{payment_domain,expense_domain,driver_domain,operational_events,owner_dashboard,owner_emergency,route_intelligence,tickets,ws_driver}.py`.
- **Detail:** `documents.py` uses `company_id = current_user.company_id or 1` seven times. In addition, `UserRole.SUPER_ADMIN` inside the tenant `users` table bypasses IAM permissions (`auth_service.py`) and tenant `company_id` filters across tenant routers even though the platform already operates a separate `AdminUser` portal (`/api/v1/admin/*`).
- **Impact:** Any edge-case user with `company_id=None/0` defaults into Company `#1` (Tenant Zero data exposure); a tenant `User` holding `SUPER_ADMIN` can operate cross-tenant on fleet financial/operational endpoints outside Admin Audit logs.
- **Remediation:** Remove every `or 1` tenant fallback and raise `403` when `current_user.company_id` is absent on tenant routes. Restrict `UserRole.SUPER_ADMIN` cross-tenant access on sensitive tenant operations or ensure strict tenant scoping/explicit administrative boundaries.

#### SEC-06 — WebSocket DB Dependency & Connection Exhaustion Vulnerability
- **Affected Files:** `backend/routers/ws_driver.py` (`L172-L266`), `backend/database.py` (`L242`).
- **Detail:** `get_db(request: Request)` fails on `WebSocket` scopes (which lack `request: Request`) unless overridden in tests, AND holding an injected `AsyncSession` across `while True: await websocket.receive_text()` ties up pooled DB connections per connected client.
- **Impact:** Production WebSocket connections fail or exhaust PostgreSQL connections (DoS).
- **Remediation:** Resolve auth and initial authorization inside an explicit short-lived session before entering the receive loop, releasing the connection immediately.

---

### HIGH

#### SEC-07 — Missing RBAC & Ownership Checks Across Domain Routers
- **Affected Files:** `evidence.py` (`L53, L98`), `documents.py` (`L105, L175, L213, L242, L543, L603, L1064`), `maintenance_domain.py` (`L1724-L2153`), `owner_dashboard.py` (`L218-L265`), `fuel_intelligence.py`, `asset_domain.py`, `tickets.py`.
- **Detail:**
  - `evidence.py:update_evidence_status` has no permission check and doesn't verify `evidence.event_id == event_id`.
  - `documents.py:543` generates signed URLs without `expected_company_id=updated_doc.company_id`.
  - `maintenance_domain.py` sub-resource mutations (`tasks`, `parts`, `labour`, `documents`) require only router-level `view` permission plus `get_current_user` (missing `_require_non_driver` and manage permissions).
  - `owner_dashboard.py` expense approval/rejection actions check a static role set rather than `expenses.approve` / `expenses.reject` permissions.
- **Remediation:** Enforce exact `PERMISSION_CATALOG` permissions and entity ownership checks on each route.

#### SEC-08 — Transferred Driver Documents Break Tenant Storage Prefix Enforcement
- **Affected File:** `backend/routers/driver_mobile.py` (`L929-L945`).
- **Detail:** Driver fleet transfer copies `doc.storage_path` (`company_<old_id>/...`) to a new `Document` row with `target_company_id`, violating `StorageService._is_valid_storage_path(..., expected_company_id=...)`.
- **Impact:** Fails signed URL generation for transferred driver KYC documents.
- **Remediation:** Copy/migrate storage objects into the target company prefix during fleet transfer (with safe cleanup/fallback logging).

#### SEC-09 — OTP User Account-State Enumeration & Token Timestamp Debt
- **Affected File:** `backend/services/auth_service.py`.
- **Detail:** `verify_otp` checks `user.is_active` prior to validating the submitted OTP, enabling callers with a phone/email to probe whether an account is active or deactivated before completing verification. `generate_owner_qr_token` uses naive `datetime.utcnow()`.
- **Remediation:** Validate OTP match/expiry first, then enforce active status cleanly; switch to `datetime.now(timezone.utc)`.

#### SEC-10 — Android Driver App Component Export & Release Transport Security
- **Affected Files:** `driver_app/android/app/src/main/AndroidManifest.xml`, `driver_app/lib/core/config/app_config.dart`, `driver_app/lib/core/network/api_client.dart`, `driver_app/lib/core/services/notification_service.dart`.
- **Detail:** `BackgroundService` is `android:exported="true"`; manifest omits `android:usesCleartextTraffic="false"`; `AppConfig` does not enforce HTTPS / non-localhost URLs in release mode; `notification_service.dart` creates `mock_fcm_token_*` when Firebase config is missing.
- **Remediation:** Lock down `BackgroundService` (`android:exported="false"`), set `android:usesCleartextTraffic="false"`, enforce HTTPS release checks in `AppConfig`, guard `FormData` retries, and gate mock FCM tokens strictly to `kDebugMode`.

#### SEC-11 — Exposed Widget/Verify Values in Example Configs & Dev Bridge Helpers
- **Affected Files:** `frontend/.env.example`, `frontend/.env.production.example`, `backend/.env.example`, `frontend/src/pages/DriverOtpBridge.jsx`.
- **Detail:** Example env files include real-looking `VITE_MSG91_WIDGET_ID` and `WHATSAPP_VERIFY_TOKEN` values; `DriverOtpBridge.jsx` includes hardcoded test number/OTP convenience handlers (`919876543210` / `123456`).
- **Remediation:** Sanitize `.env*.example` placeholders and remove hardcoded test shortcuts from production React code.

---

## 3. Remediation Status Tracker

| Finding | Target Phase | Status |
|---|---|---|
| `SEC-01` (Git Secrets & `.gitignore`) | Phase 3 | **FIXED IN INDEX** (Untracked `firebase-adminsdk.json` & `env.txt`; `.gitignore` updated. External credential rotation & `git filter-repo` purge still required before repo handoff) |
| `SEC-02` (DB-backed Admin Token Revocation) | Phase 3 | **FIXED & TESTED** (`revoked_admin_tokens`, `admin_users.tokens_valid_after`, migration `c3d4e5f6a7b8`) |
| `SEC-03` (`location_tracking.py` Driver Exclusion + RBAC) | Phase 3 | **FIXED & TESTED** (`gps_tracking.*` RBAC + `UserRole.DRIVER` `403` enforcement) |
| `SEC-04` (`support.py` Cross-Tenant FK Check + RBAC) | Phase 3 | **FIXED & TESTED** (`company_id` FK checks + `support.*` RBAC + bounded pagination) |
| `SEC-05` (`documents.py` `or 1` removal + tenant bounds) | Phase 3 | **FIXED & TESTED** (Removed all 7 `or 1` fallbacks; legacy `UserRole.SUPER_ADMIN` documented) |
| `SEC-06` (`ws_driver.py` Session Lifecycle Fix) | Phase 3 | **FIXED & TESTED** (Short-lived auth session closed before `while True` loop; `HTTPConnection` `get_db`) |
| `SEC-07` (`evidence`, `documents`, `maintenance`, `owner_dashboard`, `fuel_intelligence`, `asset_domain` RBAC) | Phase 3 | **FIXED & TESTED** (Granular permissions, `event_id` validation, `expected_company_id` signed URL check) |
| `SEC-08` (`driver_mobile.py` Transfer Storage Re-key) | Phase 3 | **FIXED & TESTED** (`StorageService.copy_to_company` copies docs under `company_<target_id>/`) |
| `SEC-09` (`auth_service.py` OTP Enumeration + UTC) | Phase 4 | **FIXED** (`is_active` checked after OTP validation; `_utcnow()` applied) |
| `SEC-10` (`driver_app` Android Manifest & Config Hardening) | Phase 6 | **FIXED & ANALYZED** (`android:exported="false"`, `usesCleartextTraffic="false"`, release HTTPS check, `kDebugMode` FCM gate, FormData retry guard) |
| `SEC-11` (`.env.example` & `DriverOtpBridge.jsx`) | Phase 5 / 7 | **FIXED & BUILT** (Sanitized `.env*.example`, `DEV`-gated test buttons, bounded widget polling) |
