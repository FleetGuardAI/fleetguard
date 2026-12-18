# The Vahan — Environment Variables Reference

Template files are checked in at `.env.example` (root overview), `backend/.env.example`, `frontend/.env.example`, `frontend/.env.production.example`, and `admin-frontend/.env.example`.

---

## 1. Backend Variables (`backend/config.py`)

### Core & Database
| Variable | Required | Default | Description |
|---|---|---|---|
| `APP_NAME` | No | `FleetGuard TMS` | Application display name |
| `APP_VERSION` | No | `0.1.0` | Service version |
| `DEBUG` | No | `False` | Enables FastAPI OpenAPI docs (`/docs`, `/redoc`) when `True`; keep `False` in production |
| `DATABASE_URL` | **Yes** | — | Async SQLAlchemy URL (`postgresql+asyncpg://...`). Supabase port `5432` is normalized to pooler `6543` (`database.py`) |
| `OVERRIDE_DATABASE_URL` | No | — | Optional override consumed by `backend/migrations/env.py` |
| `DB_SCHEMA` | No | — | Optional Postgres schema search path for Alembic (`env.py`) |

### Security, JWT, Cookies & Encryption
| Variable | Required | Default | Description |
|---|---|---|---|
| `SECRET_KEY` | **Yes** | — | Tenant user JWT signing key (min 32 chars) |
| `ADMIN_JWT_SECRET` | **Yes (Prod)** | — | Separate Super Admin JWT signing key (min 32 chars; isolated from `SECRET_KEY`) |
| `FIELD_ENCRYPTION_KEY` | **Yes (Prod)** | — | Fernet/32-byte encryption key for external GPS/telematics credentials at rest (`credential_crypto.py` / `encryption.py`) |
| `OTP_RECIPIENT_FINGERPRINT_KEY` | Recommended | — | HMAC key for OTP recipient audit/tracking hashes |
| `OTP_PREVIOUS_FINGERPRINT_KEY` | No | — | Previous fingerprint key for zero-downtime key rotation |
| `ALGORITHM` | No | `HS256` | JWT signing algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | No | `60` | Access token TTL (minutes) |
| `REMEMBER_ME_EXPIRE_DAYS` | No | `30` | Extended session lifetime |
| `PASSWORD_RESET_EXPIRE_MINUTES` | No | `30` | Password reset token TTL |
| `PASSWORD_RESET_DEBUG_RETURN_TOKEN` | No | `False` | Must be `False` in production |
| `AUTH_COOKIE_NAME` | No | `fg_access_token` | HttpOnly access cookie name |
| `REFRESH_COOKIE_NAME` | No | `fg_refresh_token` | HttpOnly refresh cookie name |
| `CSRF_COOKIE_NAME` | No | `fg_csrf_token` | Double-submit CSRF cookie name |
| `COOKIE_SECURE` | No | Env-derived | `True` in production (Render) |
| `COOKIE_SAMESITE` | No | `lax` | Cookie `SameSite` (`lax`, `strict`, `none`) |
| `COOKIE_DOMAIN` | No | `None` | Cookie domain override |
| `CORS_ORIGINS` | **Yes (Prod)** | Local + Vercel defaults | Allowed origins JSON array or comma-separated list |
| `RATE_LIMIT_ENABLED` | No | `True` | SlowAPI request rate limiting toggle |
| `TRUSTED_PROXY_COUNT` | No | `1` | Reverse-proxy hops for client IP extraction |
| `REDIS_URL` | No | `None` | Optional Redis URL for rate limiter/cache (falls back safely without Redis) |

### Storage, OTP, AI, OCR, Maps & Telematics
| Variable | Required | Default | Description |
|---|---|---|---|
| `SUPABASE_URL` | **Yes (Prod Uploads)** | `None` | Supabase project URL |
| `SUPABASE_KEY` | **Yes (Prod Uploads)** | `None` | Supabase service-role key for storage bucket access |
| `SUPABASE_STORAGE_BUCKET` | No | `fleetguard-uploads` | Supabase storage bucket name |
| `OTP_PROVIDER` | No | `MSG91` | Active OTP provider |
| `OTP_MOCK_MODE` | No | `False` | Development OTP bypass; must be `False` in production |
| `MSG91_AUTH_KEY` | Conditional | `None` | MSG91 server API key |
| `MSG91_TEMPLATE_ID` | Conditional | `None` | MSG91 SMS template ID |
| `MSG91_WIDGET_ID` | Conditional | `None` | MSG91 web/mobile widget ID |
| `MSG91_WIDGET_TOKEN` | Conditional | `None` | MSG91 widget verification token |
| `OPENAI_API_KEY` | Optional | `None` | LLM API key for AI Copilot & document extraction |
| `GEMINI_API_KEY` | Optional | `None` | Optional Gemini key |
| `OPENAI_MODEL` | No | `gpt-4o` | Model identifier for Copilot |
| `LLM_BASE_URL` | Optional | `None` | Custom OpenAI-compatible base URL |
| `OCR_PROVIDER` | No | `ocr_space` | Document OCR provider |
| `OCR_SPACE_API_KEY` | Optional | `None` | OCR.Space API key |
| `GOOGLE_MAPS_API_KEY` | Optional | `None` | Google Maps Places/Geocoding/Routes key |
| `GEOAPIFY_API_KEY` | Optional | `None` | Geoapify routing/geocoding fallback key |
| `ROUTING_PROVIDER` | No | `google` | Primary routing engine (`google`, `geoapify`, `manual`) |
| `LOCATION_PROVIDER` | No | `google` | Place autocomplete/geocoding provider (`google`, `geoapify`, `none`) |
| `TELEMATICS_WEBHOOK_SECRET` | **Yes (If using webhooks)** | `None` | Shared secret (`X-Telematics-Secret`) for hardware webhooks & Traccar forwarding |
| `ALLOW_REGISTRATION_ONLY_TELEMATICS` | No | `False` | Allow unregistered fallback matching when `True` |

### Outbox & Kafka (Optional Event Bus)
| Variable | Required | Default | Description |
|---|---|---|---|
| `KAFKA_ENABLED` | No | `False` | Enable external Kafka broker (defaults to in-process DB outbox) |
| `KAFKA_BOOTSTRAP_SERVERS` | No | `localhost:9092` | Kafka broker endpoints |
| `KAFKA_SECURITY_PROTOCOL` | No | `PLAINTEXT` | Broker security protocol |
| `KAFKA_SASL_MECHANISM` / `USERNAME` / `PASSWORD` | No | `None` | SASL credentials |
| `OUTBOX_POLL_INTERVAL_MS` | No | `1000` | In-process outbox polling interval |
| `OUTBOX_BATCH_SIZE` | No | `50` | Outbox batch size |
| `OUTBOX_MAX_RETRIES` | No | `5` | Max retries before DLQ |
| `OUTBOX_STALE_TIMEOUT_SECONDS` | No | `30` | Stale processing lock recovery |

---

## 2. Frontend & Mobile Variables

- **Web Frontend (`frontend/`)**:
  - `VITE_API_URL`: Backend base prefix (default `/api` with `vercel.json` proxy).
  - `VITE_MSG91_WIDGET_ID`, `VITE_MSG91_WIDGET_TOKEN`: Client-side OTP widget identifiers.
- **Admin Portal (`admin-frontend/`)**:
  - `VITE_ADMIN_API_URL`: Full URL to Super Admin API (`https://<host>/api/v1/admin`).
- **Owner & Driver Flutter Apps (`owner_app/`, `driver_app/`)**:
  - `--dart-define=API_BASE_URL=https://<host>`: Production backend origin (enforced HTTPS + non-local in `kReleaseMode`).
