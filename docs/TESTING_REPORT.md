# The Vahan — Testing & Verification Report

**Report Date:** December 18, 2026  
**Scope:** Automated Regression Suites, Static Analysis, Builds, Migration Checks, and End-to-End Workflow Regression Audit.

---

## 1. Automated Test & Build Results Summary

### Baseline vs. Post-Fix Verification Matrix

| Component | Command | Baseline Result | Post-Fix Result | Notes / Blockers |
|---|---|---|---|---|
| **Backend (`pytest`)** | `.\.venv\Scripts\python.exe -m pytest --ignore=tests/security/test_file_upload_security.py -q --tb=line` | `1072 passed, 15 skipped, 7 warnings in 272.58s` | **`1075 passed, 15 skipped, 7 warnings in 272.99s`** | +3 new passing tests in `tests/security/test_multi_tenant_and_rbac_hardening.py` |
| **Backend Upload Security** | `.\.venv\Scripts\python.exe -m pytest tests/security/test_file_upload_security.py -q --tb=line` | `ERROR` during collection (`ModuleNotFoundError: No module named 'pypdf'`) | **`ERROR` during collection (`ModuleNotFoundError: No module named 'pypdf'`)** | `pypdf>=5.0.0` is in `backend/requirements.txt` but missing in `backend/.venv` |
| **Backend Targeted Security & API** | `pytest` on 12 targeted files (`test_multi_tenant_and_rbac_hardening.py`, `test_auth_sessions_and_concurrency_security.py`, `test_comprehensive_audit_remediations.py`, `test_ws_driver_auth.py`, `test_location_tracking.py`, `test_owner_app_routes.py`, `test_super_admin_support_e2e.py`, `test_documents_expiry_rebuild.py`, `test_maintenance_rebuild.py`, `test_event_isolation.py`, `test_fuel_tenant_isolation.py`) | — | **`60 passed` (verified prior to `iam_service.py` update); full suite + `13 passed` in `test_fuel_intelligence_api.py` + `test_hardware_production_fixes.py` passed after final edit** | `TestAlembicLinearGraph::test_single_clean_head` passes with `c3d4e5f6a7b8` |
| **Backend Migrations** | `alembic heads` & SQLite `OVERRIDE_DATABASE_URL` test | Failed on `env.py` asyncpg `statement_cache_size` arg | **`c3d4e5f6a7b8 (head)` single linear head**; `env.py` dialect check fixed | Fresh SQLite replay reaches `000_legacy_base` before PostgreSQL `CREATE TYPE` DDL (PostgreSQL required for full replay) |
| **Web Frontend Tests (`frontend/`)** | `npm test -- --run` (Vitest) | `25 passed (25)` files, `110 passed (110)` tests | **`25 passed (25)` files, `110 passed (110)` tests in 22.90s** | Preserves `AbortSignal` identity checks while enforcing `Promise.race` timeouts |
| **Web Frontend Build (`frontend/`)** | `npm run build` (`vite build`) | Exit `0` (30.46s, `authApi.js` mixed import warning) | **Exit `0` (`built in 19.42s`, 0 `authApi.js` chunk warnings)** | Dynamic import in `Login.jsx` unified to static import |
| **Admin Frontend Lint (`admin-frontend/`)** | `npm run lint` (`oxlint`) | Exit `0` (`8 warnings, 0 errors`) | **Exit `0` (`6 warnings, 0 errors`)** | Eliminated 2 `no-unused-vars` warnings in `SupportTickets.tsx` |
| **Admin Frontend Build (`admin-frontend/`)** | `npm run build` (`tsc -b && vite build`) | Exit `0` (3.85s) | **Exit `0` (`built in 2.08s`)** | Added `timeout: 30000` in `src/api.ts` |
| **Owner Flutter App (`owner_app/`)** | `dart.exe analyze --suppress-analytics` | Exit `0` (`44 info issues`) | **Exit `0` (`44 info issues`, 0 errors/warnings)** | — |
| **Driver Flutter App (`driver_app/`)** | `dart.exe analyze --suppress-analytics` | Exit `0` (`No issues found!`) | **Exit `0` (`No issues found!`)** | Verified after `AndroidManifest.xml`, `AppConfig`, `ApiClient`, `NotificationService`, `auth_repository`, and `settings_screen` updates |
| **Flutter Tests & Release APK Builds** | `flutter test` / `flutter build` | Blocked (`C:\src\flutter\bin\cache\lockfile` permissions) | **NOT RUN (Blocked by Host SDK Lockfile)** | Standard users lack write access to `C:\src\flutter\bin\cache\lockfile` on this host |

---

## 2. Product Workflow Regression Audit

Classification definitions: **PASS** (verified by reproducible test), **PARTIAL** (verified with mocks or subset of flow), **FAIL** (reproducible defect), **NOT TESTED** (missing runtime/external dependency).

| # | Workflow | Classification | Evidence / Basis |
|---|---|---|---|
| 1 | Company registration and login | **PASS** | Backend auth pytest suites + `frontend` `Login.test.jsx` (`110 passed` total Vitest tests) |
| 2 | Driver onboarding and OTP verification | **PARTIAL** | Backend driver onboarding/OTP suites pass using `MockOTPProvider`; live MSG91 SMS delivery **NOT TESTED** |
| 3 | Driver document upload and admin review | **PARTIAL** | Backend document verification/expiry suites & admin document tests pass (`MockSupabaseStorage`); `test_file_upload_security.py` blocked by missing `pypdf` |
| 4 | Vehicle creation and document upload | **PASS** | Backend vehicle domain & document router tests pass (`1075 passed`) |
| 5 | Driver assignment and unassignment | **PASS** | Backend driver domain / dispatch integrity tests pass |
| 6 | Trip creation and dispatch | **PASS** | Backend trip domain / dispatch operations integrity tests pass |
| 7 | Driver trip acceptance and status updates | **PASS** | Backend `driver_trips` and lifecycle tests pass |
| 8 | Live driver location | **PARTIAL** | Location ingestion, tracking endpoints (`test_location_tracking.py`), WebSocket auth (`test_ws_driver_auth.py`), and RBAC/driver-exclusion tests pass; live Flutter background GPS execution **NOT TESTED** on device |
| 9 | Trip history and route playback | **PASS** | `test_location_tracking.py` & tracking pagination/downsampling tests pass |
| 10 | Expense submission with photo upload | **PARTIAL** | Backend expense submission and receipt OCR (`MockSupabaseStorage`) pass; live OCR.Space API and Flutter APK upload **NOT TESTED** |
| 11 | Expense approval and rejection | **PASS** | Backend expense domain & hardened `owner_dashboard` (`expenses.approve` / `expenses.reject`) RBAC tests pass |
| 12 | Payments and settlements workflow | **PASS** | Backend payment domain / settlement / ledger pytest suites pass |
| 13 | Notifications and read status | **PARTIAL** | Backend notification persistence/endpoints pass; live Firebase FCM push delivery **NOT TESTED** |
| 14 | Reports and analytics | **PASS** | Backend analytics & scheduled/saved report suites pass |
| 15 | Role and permission management (IAM) | **PASS** | `test_iam_rbac_rebuild.py` & `IamRbac.test.jsx` & `test_multi_tenant_and_rbac_hardening.py` pass |
| 16 | Super Admin company/support management | **PASS** | `test_super_admin_support_e2e.py`, `test_admin_jwt_hardening.py`, DB-backed revocation tests, and `admin-frontend` build pass |
| 17 | GPS hardware asset registration | **PASS** | `test_hardware_api_router.py` & `HardwareAssets.test.jsx` pass |
| 18 | Telematics data ingestion | **PARTIAL** | `test_hardware_production_fixes.py` & `test_raw_wire_protocols_and_forwarder.py` pass; live Traccar server integration **NOT TESTED** |
| 19 | AI Copilot | **PARTIAL** | Backend copilot proposal/memory suites & `copilotStreaming.test.jsx` pass with deterministic stubs; live OpenAI/Gemini responses **NOT TESTED** |
| 20 | Trip Intelligence | **PARTIAL** | Backend `test_fuel_intelligence_api.py` & intelligence suites pass; live Google/Geoapify paid quota paths **NOT TESTED** |
| 21 | Owner App API & mobile UI | **PARTIAL** | `test_owner_app_routes.py` passes on backend; `owner_app` passes `dart analyze`; Flutter widget tests & APK build **NOT TESTED** due to host SDK lockfile permissions |
| 22 | Driver App API & mobile UI | **PARTIAL** | Backend `driver_mobile` & fleet transfer storage re-key tests pass; `driver_app` passes `dart analyze` (`0` issues); Flutter widget tests & APK build **NOT TESTED** due to host SDK lockfile permissions |
