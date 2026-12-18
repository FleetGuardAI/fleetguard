# The Vahan — Known Limitations & Residual Technical Debt

This document records verified gaps, environment constraints, and unverified areas that remain open after the December 2026 cleanup and security hardening pass.

---

## 1. Security & Secrets Exposure Remediation Scope

1. **Historical Git Blobs (`backend/firebase-adminsdk.json`, `env.txt`)**:
   - Both files were removed from the tracked Git index (`git rm --cached`) and added to `.gitignore`.
   - **Limitation:** Removing files from `HEAD` does **not** purge their contents from historical Git commits (`3f5b780`, `38c7f00`). Prior to granting external repository access to an acquirer, rotate the Firebase service account credentials (`fleetguard-d4bd4`), rotate any exposed tokens, and rewrite Git history with `git filter-repo` or BFG.
2. **Legacy `UserRole.SUPER_ADMIN` Bypasses in Tenant Models**:
   - Platform administration is moving toward isolated `AdminUser` accounts (`/api/v1/admin/*`, `ADMIN_JWT_SECRET`). However, some legacy tenant routers (`documents.py`, `expense_domain.py`, `payment_domain.py`, `driver_domain.py`, `operational_events.py`, `ws_driver.py`) still include explicit `UserRole.SUPER_ADMIN` branches for backward compatibility. New deployments should avoid assigning `UserRole.SUPER_ADMIN` to tenant `users` rows and use `AdminUser` instead.

---

## 2. Database & Migration Constraints

1. **PostgreSQL Required for Fresh Migration History Replay**:
   - Although `backend/migrations/env.py` was hardened to guard asyncpg-specific `connect_args` and `SET statement_timeout = 0` when running against non-Postgres URLs, early historical migrations (`000_legacy_base.py`, `20260820_1806_c2557519ddca_fix_ticket_enums.py`) execute PostgreSQL-only `CREATE TYPE`/`ALTER TYPE` SQL. Fresh schema bootstrap from migration history must target PostgreSQL (`alembic upgrade head`).
2. **Floating-Point Financial Columns in Older Tables**:
   - `payment_domain` tables use `NUMERIC(14, 2)`, whereas 16 older models (`expenses`, `tickets`, `trips`, `fuel_logs`, `maintenance_records`, `spare_parts`, etc.) still store monetary/cost columns as binary `Float`. Altering these columns in production requires a dedicated PostgreSQL migration tested against live data sizes.
3. **Startup Schema Patcher (`backend/infrastructure/database_patcher.py`)**:
   - `apply_schema_patches` still executes imperative startup DDL on PostgreSQL boots (`backend/main.py`). This can add cold-start latency and DDL lock contention when scaling multiple backend workers.

---

## 3. Environment & Build Verification Blockers Observed on Audit Host

1. **Missing Packages in Local `backend/.venv` vs `backend/requirements.txt`**:
   - `pypdf>=5.0.0`, `supabase`, `google-cloud-documentai==2.27.0`, and `aiokafka==0.14.0` are listed in `backend/requirements.txt` (`supabase` / `pypdf` needed for PDF sanitization tests), but were absent from `backend/.venv`. Consequently, `tests/security/test_file_upload_security.py` failed collection with `ModuleNotFoundError: No module named 'pypdf'`.
2. **Flutter CLI (`flutter test` / `flutter build`) Host Lockfile Permission Block**:
   - On this Windows workstation, `C:\src\flutter\bin\cache\lockfile` is writable only by Administrators (`ReadAndExecute` for `Everyone`), causing `flutter test` and `flutter build apk` to fail before invoking Dart tooling. Static analysis was verified directly using `dart.exe analyze --suppress-analytics`, leaving Flutter widget tests and APK release builds to run in CI (`.github/workflows/build-owner-app.yml`, `.github/workflows/build-driver-app.yml`).
3. **External Live Service Dependencies**:
   - Live third-party behavior for MSG91 SMS/widget verification, Supabase Storage bucket policies/signed URLs, OCR.Space, Google Maps/Geoapify quotas, Firebase FCM push delivery, and Traccar live hardware TCP forwarding were audited in source code and mocked test suites rather than live production third-party accounts.

---

## 4. Code Structure & Client Observations

1. **Oversized Backend Routers & Services**:
   - `maintenance_domain.py` (`2,192` lines), `driver_mobile.py` (`1,555` lines), `location_tracking.py` (`1,528` lines), `expense_domain.py`, `iam_domain.py`, `driver_domain.py`, `auth_service.py`, and `copilot_tools.py` contain mixed query/orchestration helpers. They were hardened surgically without full module splits to preserve backward API compatibility.
2. **Redundant Router Mounts & Unmounted Legacy Files**:
   - `backend/main.py` mounts several routers under multiple prefixes (`/api`, `/api/v1`, `/v1`, root) to support deployed web and mobile clients. `backend/routers/receipts.py` and `backend/routers/predictions.py` remain unmounted.
3. **`owner_app` Analyzer Info Diagnostics & `admin-frontend` Warnings**:
   - `owner_app` reports `44` `info`-level diagnostics (`deprecated_member_use`, `use_build_context_synchronously`, `prefer_const_constructors`; `0` errors/warnings). `admin-frontend` reports `6` `oxlint` warnings (`react(set-state-in-effect)`, `react(only-export-components)`, `0` errors) and uses native `window.confirm` / `alert` dialogs in admin views.
4. **In-App `driver_app` FormData on 401**:
   - After hardening `driver_app` `ApiClient`, expired-session `401` responses still refresh the access token silently, but non-replayable multipart `FormData` uploads are no longer automatically retried (`Dio` throws on finalized `FormData` streams); the user/queue must re-submit the upload cleanly.
