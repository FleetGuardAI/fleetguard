# The Vahan — API Overview

All backend routes are mounted in `backend/main.py` (`API_PREFIX = "/api"`). Several routers also include internal prefixes (`/api/v1/...` or `/v1/...`) and dual mounts for backward compatibility across the React web dashboard, Flutter Owner App, and Flutter Driver App.

---

## 1. Health & Diagnostics

| Prefix / Path | Router | Purpose | Auth |
|---|---|---|---|
| `/`, `/health`, `/api/v1/health/cors` | `main.py` | Service health check & CORS diagnostics | Public |

---

## 2. Authentication, IAM & Tenant Management

| Base Prefix | Router | Key Capabilities |
|---|---|---|
| `/api/v1/auth` | `routers/auth.py` | Company registration, password login, refresh, logout (`AuthSession` revocation), `/me`, company update, forgot/reset password, OTP request/verify/resend, Owner QR pairing, FCM token registration |
| `/api/v1/iam` | `routers/iam_domain.py` | Tenant users, invitations, custom/predefined roles, granular `PERMISSION_CATALOG` overrides, departments, IAM audit logs, session revocation |
| `/api/v1/audit` | `routers/audit_center.py` | Audit log KPIs, facets, filtering, event investigation, security alerts, retention policies |

---

## 3. Core Fleet Operations (Web & Owner App)

| Prefix(es) | Router | Key Capabilities |
|---|---|---|
| `/api/dashboard`, `/api/v1/dashboard` | `routers/dashboard.py` | Fleet KPIs, recent activity, operations engine summary |
| `/api/v1/owner/dashboard` | `routers/owner_dashboard.py` | Owner App mobile KPIs, alerts, trip tracking links, expense approval/rejection (`expenses.approve` / `expenses.reject`), POD viewing |
| `/api/vehicles`, `/v1/vehicles`, `/api/v1/vehicles` | `routers/vehicle_domain.py` | Vehicle CRUD, compliance dates, assignment state |
| `/api/v1/drivers`, `/api/v1/driver-qualifications` | `routers/driver_domain.py`, `routers/driver_qualification.py` | Driver CRUD, approval/status, fleet transfer approvals, driver qualifications & verification |
| `/api/v1/trips` | `routers/trip_domain.py` | Trip lifecycle, dispatch, asset recommendations, settlements, telemetry breadcrumbs, public shareable tracking links (`/api/v1/public/track/{token}`) |
| `/api/v1/maintenance`, `/api/v1/vehicles/{id}/maintenance` | `routers/maintenance_domain.py` | Preventive/corrective schedules, maintenance jobs, tasks, spare parts inventory & movements, labour, breakdowns, documents |
| `/api/v1/tyres` | `routers/tyre_domain.py` | Tyre inventory, mounting/rotation/retread/retirement lifecycle |
| `/api/assets`, `/v1/assets`, `/api/v1/assets` | `routers/asset_domain.py` | Hardware GPS/IoT asset registry, encrypted telematics credentials, GPS provider accounts (Traccar sync/test) |

---

## 4. Finance, Fuel, Documents & Events

| Prefix(es) | Router | Key Capabilities |
|---|---|---|
| `/api/expenses`, `/v1/expenses`, `/api/v1/expenses` | `routers/expense_domain.py` | Receipt OCR upload, expense submission, approval/rejection workflows |
| `/api/payments`, `/v1/payments`, `/api/v1/payments` | `routers/payment_domain.py` | Vendors, payout requests, driver advances, payment transactions, reconciliation, ledger entries (`NUMERIC(14,2)`) |
| `/api/tickets` | `routers/tickets.py` | Legacy expense ticket bridge (driver excluded) |
| `/api/fuel`, `/api/v1/fuel`, `/fuel`, `/api/v1/fuel-domain` | `routers/fuel.py`, `routers/fuel_domain.py` | Fuel logs, continuous fuel tank state & drop/theft transactions |
| `/api/v1/intelligence/fuel`, `/api/v1/intelligence` | `routers/fuel_intelligence.py`, `routers/fleet_intelligence.py` | Fuel anomaly detection, financial impact, fleet risk/intelligence summary |
| `/api/v1/documents` | `routers/documents.py` | Document upload/OCR metadata extraction, verification (`approve`/`reject`), expiry config & alerts, corporate permit entities |
| `/api/v1/events`, `/api/v1/events/{event_id}/evidence` | `routers/operational_events.py`, `routers/evidence.py` | Immutable operational event stream & attached evidence (`PENDING`/`COMPLETED`/`FAILED`) |
| `/api/v1/analytics` | `routers/analytics.py` | Financial, fleet, driver, compliance analytics, scheduled/saved custom report generation & export |
| `/api/v1/copilot` | `routers/copilot.py` | AI Fleet Copilot chat, streaming SSE responses, conversation memory, trip proposals, finding resolutions |

---

## 5. Telematics, Maps, Support & Mobile Apps

| Prefix(es) | Router | Key Capabilities |
|---|---|---|
| `/api/location` | `routers/location.py` | Place autocomplete, place details, reverse geocoding |
| `/api/v1/routes`, `/v1/trips/...` | `routers/route_intelligence.py` | Route calculation (Google/Geoapify/OSRM failover), route deviation alerts |
| `/api/v1/tracking`, `/v1/tracking`, `/api/tracking` | `routers/location_tracking.py` | Live fleet locations, driver trip telemetry, GPS history playback, analytics (RBAC `gps_tracking.*`, drivers excluded) |
| `/api/v1/tracking/telematics` | `routers/telematics.py` | Hardware webhook, Traccar forwarder ingestion (`/traccar`), report ingestion |
| `/api/v1/driver-app/*`, `/api/v1/fleet/invite*` | `routers/driver_mobile.py`, `driver_trips.py`, `driver_expenses.py`, `driver_inspection.py`, `driver_pod.py`, `driver_emergency.py`, `driver_wallet.py`, `fleet_invite.py` | Driver QR onboarding, OTP auth, fleet transfer, duty clock, GPS batches, trip acceptance/POD/selfies, expense claims, pre-trip inspections, SOS/assistance, driver wallet |
| `/api/v1/support/tickets`, `/api/support/tickets` | `routers/support.py` | Company owner support tickets & public messages |
| `/api/v1/emergency` | `routers/owner_emergency.py`, `notifications.py` | SOS alert handling & in-app notifications |
| `/api/v1/ws` | `routers/ws_driver.py` | Authenticated WebSockets `/driver/{driver_id}` and `/fleet/{company_id}` |

---

## 6. Super Admin Portal (`/api/v1/admin/*`)

Mounted from `admin_auth.py`, `admin_support.py`, `admin_dashboard.py`, `admin_documents.py`, `admin_audit.py`, `admin_passwords.py`. Requires `AdminUser` JWT (`ADMIN_JWT_SECRET`) checked against `revoked_admin_tokens` / `tokens_valid_after` and `require_admin_permission(...)`.

> **Unmounted Legacy Files:** `backend/routers/receipts.py` and `backend/routers/predictions.py` exist in the repository but are not mounted in `backend/main.py`.
