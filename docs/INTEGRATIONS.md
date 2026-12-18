# The Vahan — External Integrations Audit & Reference

---

## 1. MSG91 (OTP & Widget Verification)
- **Purpose:** Phone/email OTP dispatch, resend, and widget token verification for Owner Web Login (`Login.jsx`), Driver OTP Bridge (`DriverOtpBridge.jsx`), and Driver App onboarding.
- **Configuration:** `MSG91_AUTH_KEY`, `MSG91_TEMPLATE_ID`, `MSG91_WIDGET_ID`, `MSG91_WIDGET_TOKEN`, `OTP_PROVIDER`, `OTP_MOCK_MODE`, plus frontend `VITE_MSG91_WIDGET_ID` / `VITE_MSG91_WIDGET_TOKEN`.
- **Call Sites:** `backend/services/otp_service.py` (uses scoped `httpx.AsyncClient(timeout=15.0)`), `backend/services/auth_service.py`, `backend/routers/driver_mobile.py`.
- **Security & Failure Behavior:** Database-backed `otp_transactions` (`FG-SEC-002`) bind `req_id` to normalized phone/email, enforce expiration and atomic consumption, check active status only after OTP validation (preventing account-state enumeration), and return HTTP `500` if MSG91 is selected in non-mock mode without credentials.
- **Required for Core Operation:** Optional only when `OTP_MOCK_MODE=true` (dev/test) or password login is used; required for live SMS OTP.

---

## 2. Supabase (PostgreSQL Database & Object Storage)
- **Purpose:** Managed PostgreSQL hosting (with Row-Level Security) and private object storage (`fleetguard-uploads`) for driver KYC documents, vehicle compliance files, expense receipts, POD signatures, and payment proofs.
- **Configuration:** `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_KEY`, `SUPABASE_STORAGE_BUCKET`.
- **Call Sites:** `backend/database.py` (port `5432 -> 6543` pooler rewrite), `backend/services/file_upload_service.py` (`StorageService`).
- **Security & Failure Behavior:** `StorageService` verifies image magic bytes/EXIF stripping via Pillow, checks PDF active content/structure via `pypdf` (`validate_pdf_structure`), assigns UUID filenames inside `company_<id>/` prefixes, validates `_is_valid_storage_path(..., expected_company_id=...)` before generating signed URLs, and now copies transferred driver documents into the destination company namespace (`copy_to_company`). Falls back to `MockSupabaseStorage` strictly inside `pytest` (`sys.modules`).
- **Required for Core Operation:** **Yes** for production persistence and file storage.

---

## 3. OCR.Space & AI/LLM Extraction (OpenAI / Gemini)
- **Purpose:** Receipt and compliance document text extraction (`Receipt OCR`, `Document Intelligence`, and `AI Fleet Copilot`).
- **Configuration:** `OCR_PROVIDER`, `OCR_SPACE_API_KEY`, `OPENAI_API_KEY`, `OPENAI_MODEL`, `LLM_BASE_URL`, `GEMINI_API_KEY`.
- **Call Sites:** `backend/infrastructure/ocr/provider.py` (uses scoped `httpx.AsyncClient(timeout=30.0)`), `backend/services/ai_extraction_service.py`, `backend/routers/copilot.py`.
- **Failure Behavior:** Bounded HTTP timeouts (`30s`), size limits (`MAX_OCR_FILE_SIZE_BYTES`), and graceful fallback to manual metadata entry when keys are absent or external calls fail.
- **Required for Core Operation:** **Optional** (core fleet, dispatch, expense, and settlement workflows work without external AI/OCR keys).

---

## 4. Maps, Geocoding & Routing (Google Maps / Geoapify / OSRM)
- **Purpose:** Address autocomplete, reverse geocoding, multi-provider route calculation, toll/distance estimation, and route deviation analytics.
- **Configuration:** `GOOGLE_MAPS_API_KEY`, `GEOAPIFY_API_KEY`, `LOCATION_PROVIDER`, `ROUTING_PROVIDER`, `DEFAULT_TOLL_RATE_PER_KM`.
- **Call Sites:** `backend/services/location_provider.py`, `backend/services/routing/{engine,google_provider,geoapify_provider,osrm_provider}.py`, `backend/routers/location.py`, `backend/routers/route_intelligence.py`.
- **Hardening Applied:** Replaced leaked per-instance `self.client = httpx.AsyncClient(...)` in `LocationProvider`, `GoogleRoutesProvider`, `GeoapifyRoutesProvider`, and `OSRMProvider` with context-managed `async with httpx.AsyncClient(timeout=...)` clients (`10s`/`12s`). `RoutingEngine` fails over automatically to OSRM if primary provider fails or lacks keys.
- **Required for Core Operation:** **Optional** (OSRM provides key-free road-route fallback; dev/test mocks exist in `LocationProvider` only when `OTP_MOCK_MODE` or `TESTING` is enabled).

---

## 5. Traccar & GPS Hardware Telematics
- **Purpose:** Real-time ingestion of GPS pings and device health from Traccar servers (`docker-compose.traccar.yml`), direct hardware webhooks, and provider accounts.
- **Configuration:** `TELEMATICS_WEBHOOK_SECRET`, `ALLOW_REGISTRATION_ONLY_TELEMATICS`, `FIELD_ENCRYPTION_KEY`.
- **Call Sites:** `backend/routers/telematics.py`, `backend/services/hardware_service.py`, `backend/services/traccar_service.py`.
- **Security & Failure Behavior:** Hardware and provider credentials are encrypted at rest with Fernet (`utils/credential_crypto.py`) and SSRF-validated (`utils/url_safety.py`, `follow_redirects=False` on `10s`/`15s` `httpx.AsyncClient` calls). Traccar forwarder and webhook ingestion validate `X-Telematics-Secret` and deduplicate telemetry by IMEI/device & timestamp.
- **Required for Core Operation:** **Optional** (Driver App mobile GPS continues operating independently when external hardware telematics are not connected).
