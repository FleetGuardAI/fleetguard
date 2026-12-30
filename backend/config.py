"""
FleetGuard — Application Configuration
Loads settings from environment variables / .env file using Pydantic Settings.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import field_validator, model_validator, Field
from typing import Optional, Any, List, Literal


class Settings(BaseSettings):
    """Central configuration for the FleetGuard backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Application ---
    APP_NAME: str = "FleetGuard TMS"
    APP_VERSION: str = "0.1.0"
    APP_ENV: str = "development"
    DEBUG: bool = False

    # --- Database ---
    # PostgreSQL (production):
    # DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/fleetguard
    DATABASE_URL: str

    # --- OpenAI / Gemini LLM Configuration ---
    OPENAI_API_KEY: Optional[str] = None
    GEMINI_API_KEY: Optional[str] = None
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    OPENAI_MODEL: str = "gpt-4o"
    OPENAI_FAST_MODEL: str = "gpt-4o-mini"
    OPENAI_REASONING_MODEL: str = "gpt-4o"
    OPENAI_VISION_MODEL: Optional[str] = None
    OPENAI_STT_MODEL: str = "gpt-4o-mini-transcribe"
    OPENAI_TTS_MODEL: str = "gpt-4o-mini-tts"
    GOOGLE_TTS_API_KEY: Optional[str] = None
    LLM_BASE_URL: Optional[str] = None
    OCR_PROVIDER: str = "ocr_space"
    OCR_SPACE_API_KEY: Optional[str] = None
    # --- AI Co-Pilot ---
    COPILOT_MAX_CONTEXT_MESSAGES: int = 24
    COPILOT_MAX_CONTEXT_TOKENS: int = 12000
    COPILOT_ENABLE_SUMMARIZATION: bool = True
    COPILOT_MAX_SUMMARY_TOKENS: int = 250
    COPILOT_FAST_MODEL: Optional[str] = None
    COPILOT_REASONING_MODEL: Optional[str] = None

    # --- Fleet Intelligence Engine ---
    INTELLIGENCE_GPS_STALE_MINUTES: int = 15
    INTELLIGENCE_GPS_UNAVAILABLE_HOURS: int = 24
    INTELLIGENCE_MAINTENANCE_DUE_SOON_DAYS: int = 7
    INTELLIGENCE_MAINTENANCE_DUE_SOON_KM: float = 500.0
    INTELLIGENCE_TRIP_DELAY_THRESHOLD_HOURS: float = 2.0
    INTELLIGENCE_TRIP_DISTANCE_DEVIATION_PCT: float = 15.0
    INTELLIGENCE_FUEL_ANOMALY_DEVIATION_PCT: float = 20.0

    # --- Maps & Routing ---
    MAPS_PROVIDER: str = "google"      # "google", "none", "manual"
    GOOGLE_MAPS_API_KEY: Optional[str] = None
    GEOAPIFY_API_KEY: Optional[str] = None
    ROUTING_PROVIDER: str = "google"   # "google", "geoapify", "manual"
    LOCATION_PROVIDER: str = "google"  # "google", "geoapify", "none"
    ROUTE_CACHE_TTL_SECONDS: int = 3600
    ETA_PRO_COOLDOWN_MINUTES: int = 60
    ETA_DRAWER_COOLDOWN_MINUTES: int = 10
    DEFAULT_TOLL_RATE_PER_KM: float = 2.5  # Fallback if tolls not available
    ROUTE_DEVIATION_THRESHOLD_METERS: float = 200.0
    ROUTE_DEVIATION_RECOVERY_METERS: float = 150.0
    ROUTE_DEVIATION_CONFIRMATION_COUNT: int = 3
    ROUTE_DEVIATION_NOTIFICATION_COOLDOWN_MINUTES: int = 15

    # --- Validation Pipeline ---
    KAFKA_VALIDATION_RESULTS_TOPIC: str = "fleetguard.validation.results"

    # -----------------------------------------------------------------------
    # --- CORS ---
    CORS_ORIGINS: list[str] = [
        "https://super-admin-seven-sepia.vercel.app",
        "https://fleetgaurd-delta.vercel.app",
        "https://fleetguard-delta.vercel.app",
        "https://fleetguard-git-main-rudra810s-projects.vercel.app",
        "http://localhost:5173",
        "http://localhost:5174",
        "http://localhost:3000",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5174",
        "http://127.0.0.1:3000",
    ]

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            v_stripped = v.strip()
            if v_stripped.startswith("[") and v_stripped.endswith("]"):
                import json
                try:
                    origins = json.loads(v_stripped)
                except Exception:
                    origins = [x.strip() for x in v_stripped.strip("[]").split(",")]
            else:
                origins = [x.strip() for x in v_stripped.split(",") if x.strip()]
        elif isinstance(v, (list, tuple, set)):
            origins = list(v)
        else:
            origins = []

        # If explicit origins are provided via environment variable, use them directly
        # to ensure strict environment isolation (preventing localhost origins from leaking into production/staging)
        if origins:
            normalized: list[str] = []
            for origin in origins:
                if origin:
                    cleaned = str(origin).strip().rstrip("/")
                    # FG-SEC-048: Reject wildcard '*' to prevent credentialed CORS reflection vulnerabilities
                    if cleaned and cleaned != "*" and cleaned not in normalized:
                        normalized.append(cleaned)
            return normalized

        # Default fallback for development/testing when CORS_ORIGINS is not set in environment:
        default_origins = [
            "https://super-admin-seven-sepia.vercel.app",
            "https://fleetgaurd-delta.vercel.app",
            "https://fleetguard-delta.vercel.app",
            "https://fleetguard-git-main-rudra810s-projects.vercel.app",
            "http://localhost:5173",
            "http://localhost:5174",
            "http://localhost:3000",
            "http://127.0.0.1:5173",
            "http://127.0.0.1:5174",
            "http://127.0.0.1:3000",
        ]

        normalized: list[str] = []
        for origin in default_origins:
            if origin:
                cleaned = str(origin).strip().rstrip("/")
                if cleaned and cleaned not in normalized:
                    normalized.append(cleaned)
        return normalized


    # --- Fuel Theft & Anomaly Detection Thresholds ---
    FUEL_DROP_THRESHOLD_LITERS: float = 5.0
    FUEL_DROP_WINDOW_MINUTES: int = 5
    EMA_ALPHA: float = 0.3  # Smoothing factor for Exponential Moving Average
    FUEL_ANOMALY_WARNING_THRESHOLD: float = 10.0
    FUEL_ANOMALY_CRITICAL_THRESHOLD: float = 20.0

    # --- Fair Price Risk Threshold ---
    FAIR_PRICE_OVERAGE_PERCENT: float = 20.0

    # --- JWT Authentication ---
    # IMPORTANT: Override SECRET_KEY with a strong random value in production.
    # Generate one with: python -c "import secrets; print(secrets.token_hex(32))"
    SECRET_KEY: str
    ADMIN_JWT_SECRET: Optional[str] = None

    # --- OTP Cryptographic Identity Binding (FG-SEC-002) ---
    # Mandatory in production & staging. Never fall back to SECRET_KEY or dev constants.
    # Requires minimum 256 bits (32 bytes) of random key material generated using a CSPRNG.
    # Generate with: python -c "import secrets; print(secrets.token_hex(32))"
    OTP_RECIPIENT_FINGERPRINT_KEY: Optional[str] = None

    # Optional previous rotation key to support zero-downtime rotation of in-flight 5-minute OTPs.
    # Validated strictly whenever configured; never silently ignored.
    OTP_PREVIOUS_FINGERPRINT_KEY: Optional[str] = None

    # --- PII Field-Level Encryption (FG-SEC-030) ---
    # AES-256-GCM encryption key for sensitive PII (Aadhaar, driver license numbers) at rest.
    # Requires 256 bits (32 bytes / 64 hex characters) of key material.
    FIELD_ENCRYPTION_KEY: Optional[str] = None

    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60  # 60 minutes (1 hour per FG-SEC-053)
    REMEMBER_ME_EXPIRE_DAYS: int = 30
    PASSWORD_RESET_EXPIRE_MINUTES: int = 30

    # --- HttpOnly Cookie & Double-Submit CSRF Authentication ---
    AUTH_COOKIE_NAME: str = "fg_access_token"
    REFRESH_COOKIE_NAME: str = "fg_refresh_token"
    CSRF_COOKIE_NAME: str = "fg_csrf_token"
    COOKIE_SECURE: Optional[bool] = None
    COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "lax"
    COOKIE_DOMAIN: Optional[str] = None

    @model_validator(mode="after")
    def _resolve_cookie_defaults(self) -> "Settings":
        import logging
        import os
        import sys
        is_test_env = (
            os.environ.get("TESTING", "").lower() == "true"
            or "pytest" in sys.modules
            or bool(os.environ.get("PYTEST_CURRENT_TEST"))
        )
        if self.COOKIE_SECURE is None:
            self.COOKIE_SECURE = not (self.DEBUG or is_test_env)

        is_production = (self.APP_ENV or "").strip().lower() == "production"
        has_bad_cors = (not self.CORS_ORIGINS) or any(
            "localhost" in origin.lower() or "127.0.0.1" in origin
            for origin in self.CORS_ORIGINS
        )
        missing_redis = not (self.REDIS_URL and str(self.REDIS_URL).strip())

        if is_production:
            if has_bad_cors:
                raise ValueError(
                    "CORS_ORIGINS must not be empty or contain localhost / 127.0.0.1 when APP_ENV='production'."
                )
            if missing_redis:
                raise ValueError(
                    "REDIS_URL must be configured when APP_ENV='production' to avoid single-process in-memory rate-limit/cooldown fallbacks."
                )
        elif (not self.DEBUG) and (not is_test_env):
            cfg_logger = logging.getLogger("fleetguard.config")
            if has_bad_cors:
                cfg_logger.critical(
                    "Startup config alert: DEBUG=False outside pytest with empty or localhost CORS_ORIGINS."
                )
            if missing_redis:
                cfg_logger.critical(
                    "Startup config alert: DEBUG=False outside pytest with unset REDIS_URL (falling back to in-memory rate limits/cooldowns)."
                )
        if (self.MAPS_PROVIDER or "").strip().lower() == "google" and not (
            self.GOOGLE_MAPS_API_KEY and str(self.GOOGLE_MAPS_API_KEY).strip()
        ):
            logging.getLogger("fleetguard.config").warning(
                "MAPS_PROVIDER='google' but GOOGLE_MAPS_API_KEY is not configured; map/route/geocode calls will use cached/fallback responses."
            )
        return self



    # In DEBUG this can help local testing of forgot-password without SMS/email integration.
    # --- MSG91 OTP ---
    MSG91_AUTH_KEY: Optional[str] = None
    MSG91_TEMPLATE_ID: Optional[str] = None
    MSG91_WIDGET_ID: Optional[str] = None
    MSG91_WIDGET_TOKEN: Optional[str] = None
    OTP_PROVIDER: str = "MSG91"
    OTP_MOCK_MODE: bool = False
    PASSWORD_RESET_DEBUG_RETURN_TOKEN: bool = False

    # --- Kafka (Event Bus) ---
    KAFKA_ENABLED: bool = False
    KAFKA_BOOTSTRAP_SERVERS: str = "localhost:9092"
    KAFKA_SECURITY_PROTOCOL: str = "PLAINTEXT"
    KAFKA_SASL_MECHANISM: str | None = None
    KAFKA_SASL_USERNAME: str | None = None
    KAFKA_SASL_PASSWORD: str | None = None
    KAFKA_OPERATIONAL_EVENTS_TOPIC: str = "operational-events"

    # --- Dead Letter Queue (DLQ) ---
    DLQ_TOPIC_NAME: str = "fleetguard.dlq"
    DLQ_INCLUDE_STACK_TRACE: bool = False

    # --- Outbox Worker (No-Kafka / In-Process Mode) ---
    OUTBOX_POLL_INTERVAL_MS: int = 1000
    OUTBOX_BATCH_SIZE: int = 50
    OUTBOX_MAX_RETRIES: int = 5
    OUTBOX_STALE_TIMEOUT_SECONDS: int = 30

    # --- Supabase Storage ---
    SUPABASE_URL: str | None = None
    SUPABASE_KEY: str | None = None

    # --- Rate Limiting (FG-SEC-021) ---
    RATE_LIMIT_ENABLED: bool = True
    TRUSTED_PROXY_COUNT: int = 1

    # --- Redis Caching & Distributed Rate Limiting ---
    REDIS_URL: Optional[str] = None
    SUPABASE_STORAGE_BUCKET: str = "fleetguard-uploads"

    # --- Telematics & Universal Hardware Ingestion ---
    TELEMATICS_WEBHOOK_SECRET: Optional[str] = None
    ALLOW_REGISTRATION_ONLY_TELEMATICS: bool = False

    # --- ULIP (Unified Logistics Interface Platform) ---
    ULIP_MODE: Literal["mock", "live"] = "mock"
    ULIP_BASE_URL: str = "https://www.ulip.dpiit.gov.in"
    ULIP_USERNAME: Optional[str] = None
    ULIP_PASSWORD: Optional[str] = None

    # --- SaaS Provisioning & Public Registration Gate ---
    ALLOW_PUBLIC_COMPANY_REGISTRATION: bool = False
    FRONTEND_APP_URL: str = "https://fleetgaurd-delta.vercel.app"
    ADMIN_FRONTEND_URL: str = "https://super-admin-seven-sepia.vercel.app"

    # --- Optional SMTP Email Delivery (Admin Invitations & Password Resets) ---
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = 587
    SMTP_USERNAME: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    SMTP_FROM_EMAIL: Optional[str] = None
    SMTP_USE_TLS: bool = True

    # --- Google Sheets API Integration (Subscription Requests Sync) ---
    GOOGLE_SHEETS_ENABLED: bool = False
    GOOGLE_SHEETS_SPREADSHEET_ID: Optional[str] = None
    GOOGLE_SHEETS_WORKSHEET_NAME: str = "Subscription Requests"
    GOOGLE_SHEETS_SERVICE_ACCOUNT_JSON: Optional[str] = None
    GOOGLE_SHEETS_SERVICE_ACCOUNT_FILE: Optional[str] = None

    # --- WhatsApp Business Cloud API ---
    WHATSAPP_ENABLED: bool = False
    WHATSAPP_API_TOKEN: Optional[str] = None
    WHATSAPP_PHONE_NUMBER_ID: Optional[str] = None
    WHATSAPP_VERIFY_TOKEN: Optional[str] = None
    WHATSAPP_APP_SECRET: Optional[str] = None
    WHATSAPP_API_VERSION: str = "v21.0"
    WHATSAPP_ALERT_TEMPLATE_NAME: str = "fleetguard_action_alert"

    # --- 3-Check Fuel Receipt Audit Engine ---
    FUEL_AUDIT_DEFAULT_KMPL: float = 4.0
    FUEL_AUDIT_MILEAGE_TOLERANCE_PCT: float = 0.25
    FUEL_AUDIT_MIN_RUPEE_IMPACT: int = 500
    FUEL_AUDIT_MAX_PUMP_DISTANCE_KM: float = 25.0
    FUEL_AUDIT_DUPLICATE_WINDOW_HOURS: int = 24

    # --- GPS Dropout & Prolonged Halt Detection ---
    GPS_SILENT_WITH_TOLL_MINUTES: int = 60
    GPS_LOCATION_JUMP_KM: float = 25.0
    GPS_STAGNANT_RADIUS_METERS: float = 200.0
    GPS_STAGNANT_DAY_MINUTES: int = 240
    GPS_STAGNANT_NIGHT_MINUTES: int = 480
    GPS_DARK_TRUCK_DAY_MINUTES: int = 300
    GPS_DARK_TRUCK_NIGHT_MINUTES: int = 540
    GPS_DROPOUT_COOLDOWN_HOURS: int = 6

    # --- Trip Settlement Slip & WhatsApp Delivery ---
    WHATSAPP_SEND_SLIP_TO_DRIVER: bool = False
    SETTLEMENT_SLIP_LOCALE: str = "hinglish"

    # --- Zero-FASTag Mode & Live Odometer Audit ---
    FASTAG_ENABLED: bool = False
    FUEL_AUDIT_MAX_ODO_VS_ROUTE_RATIO: float = 1.35
    GPS_NO_FASTAG_DAY_SILENCE_MINUTES: int = 150


settings = Settings()
