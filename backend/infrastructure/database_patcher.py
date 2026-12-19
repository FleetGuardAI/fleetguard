import logging
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("fleetguard.database_patcher")

async def apply_schema_patches(session: AsyncSession):
    """
    Safely applies schema patches (adding missing columns) 
    for databases where Alembic isn't fully managing incremental changes.
    """
    logger.info("🔧 Running database schema patcher...")
    
    # Define the patches we want to apply:
    # Format: "table_name": [("column_name", "sql_type")]
    patches = {
        "vehicles": [
            ("rc_url", "VARCHAR(500)"),
            ("insurance_url", "VARCHAR(500)"),
            ("insurance_expiry", "DATE"),
            ("puc_url", "VARCHAR(500)"),
            ("puc_expiry", "DATE"),
            ("fitness_url", "VARCHAR(500)"),
            ("fitness_expiry", "DATE"),
            ("permit_url", "VARCHAR(500)"),
            ("permit_expiry", "DATE"),
        ],
        "trips": [
            ("start_selfie_url", "VARCHAR(500)"),
            ("revenue", "FLOAT"),
            ("planned_cost", "FLOAT"),
            ("planned_fuel_liters", "FLOAT"),
            ("cargo_weight", "FLOAT"),
            ("customer_name", "VARCHAR(255)"),
            ("customer_phone", "VARCHAR(50)"),
            ("customer_contact_person", "VARCHAR(255)"),
            ("instructions", "TEXT"),
            ("tracking_share_token", "VARCHAR(64)"),
            ("tracking_share_expires_at", "TIMESTAMP WITH TIME ZONE"),
            ("waypoints", "JSONB"),
            ("lr_number", "VARCHAR(80)"),
        ],
        "companies": [
            ("business_address", "TEXT"),
            ("city", "VARCHAR(120)"),
            ("state", "VARCHAR(120)"),
            ("country", "VARCHAR(120)"),
        ],
        "drivers": [
            ("company_id", "INTEGER"),
            ("user_id", "INTEGER"),
            ("license_front_url", "VARCHAR(500)"),
            ("license_back_url", "VARCHAR(500)"),
            ("aadhaar_front_url", "VARCHAR(500)"),
            ("aadhaar_back_url", "VARCHAR(500)"),
            ("selfie_url", "VARCHAR(500)"),
            ("aadhaar_number", "VARCHAR(20)"),
            ("verification_status", "VARCHAR(50)"),
            ("face_verified", "BOOLEAN"),
            ("duty_status", "VARCHAR(50)"),
            ("last_known_lat", "FLOAT"),
            ("last_known_lng", "FLOAT"),
            ("last_location_at", "TIMESTAMP WITH TIME ZONE"),
            ("fcm_token", "VARCHAR(500)"),
        ],
        "expenses": [
            ("title", "VARCHAR(255)"),
            ("approved_amount", "FLOAT"),
            ("payment_status", "VARCHAR(50) DEFAULT 'UNPAID'"),
            ("verification_status", "VARCHAR(50) DEFAULT 'UNVERIFIED'"),
            ("submitted_by", "VARCHAR(255)"),
            ("reviewed_by", "VARCHAR(255)"),
            ("reviewed_at", "TIMESTAMP WITH TIME ZONE"),
            ("rejection_reason", "TEXT"),
            ("reviewer_notes", "TEXT"),
            ("payment_reference", "VARCHAR(255)"),
            ("paid_at", "TIMESTAMP WITH TIME ZONE"),
            ("paid_by", "VARCHAR(255)"),
            ("ocr_data", "JSONB"),
            ("fuel_liters", "FLOAT"),
            ("fuel_type", "VARCHAR(50) DEFAULT 'DIESEL'"),
            ("price_per_liter", "FLOAT"),
            ("fuel_station", "VARCHAR(255)"),
            ("odometer", "FLOAT"),
            ("expense_metadata", "JSONB"),
            ("idempotency_key", "VARCHAR(128)"),
        ],
        "maintenance_parts": [
            ("spare_part_id", "INTEGER"),
            ("stock_deducted", "BOOLEAN DEFAULT FALSE"),
        ],
        "fuel_logs": [
            ("alert_status", "VARCHAR(50) DEFAULT 'CRITICAL'"),
            ("resolution_notes", "TEXT"),
            ("resolved_by", "VARCHAR(100)"),
            ("resolved_at", "TIMESTAMP WITH TIME ZONE"),
        ],
        "documents": [
            ("document_number", "VARCHAR(150)"),
            ("issue_date", "VARCHAR(50)"),
            ("issuing_authority", "VARCHAR(255)"),
            ("is_non_expiring", "BOOLEAN DEFAULT FALSE"),
            ("non_expiring_justification", "TEXT"),
            ("non_expiring_authorized_by", "VARCHAR(255)"),
            ("document_metadata", "JSONB"),
            ("version", "INTEGER DEFAULT 1"),
            ("previous_version_id", "UUID"),
            ("trip_id", "INTEGER"),
            ("driver_id", "INTEGER"),
            ("vehicle_id", "INTEGER"),
            ("document_group", "VARCHAR(50)"),
            ("file_size", "INTEGER"),
            ("checksum_sha256", "VARCHAR(64)"),
            ("is_current", "BOOLEAN DEFAULT TRUE"),
            ("superseded_at", "TIMESTAMP WITH TIME ZONE"),
            ("is_generated", "BOOLEAN DEFAULT FALSE"),
            ("needs_manual_review", "BOOLEAN DEFAULT FALSE"),
            ("verification_code", "VARCHAR(64)"),
            ("document_status", "VARCHAR(50)"),
        ],
        "notifications": [
            ("reference_type", "VARCHAR(64)"),
            ("reference_id", "VARCHAR(100)"),
            ("action_url", "VARCHAR(255)"),
        ],
        "users": [
            ("fcm_token", "VARCHAR(500)"),
            ("user_type", "VARCHAR(30) DEFAULT 'COMPANY_OWNER'"),
            ("department_id", "INTEGER"),
            ("primary_role_id", "INTEGER"),
            ("allowed_platforms", "JSONB DEFAULT '[\"OWNER_WEB\", \"OWNER_APP\"]'::jsonb"),
            ("account_status", "VARCHAR(30) DEFAULT 'ACTIVE'"),
            ("reporting_manager_id", "INTEGER"),
            ("account_start_date", "DATE"),
            ("invited_by", "INTEGER"),
            ("last_login", "TIMESTAMP WITH TIME ZONE"),
            ("failed_login_attempts", "INTEGER DEFAULT 0"),
            ("locked_until", "TIMESTAMP WITH TIME ZONE"),
        ],
        "auth_sessions": [
            ("platform", "VARCHAR(30)"),
            ("ip_address", "VARCHAR(64)"),
            ("user_agent", "VARCHAR(255)"),
        ],
        "iam_audit_logs": [
            ("event_uuid", "VARCHAR(36)"),
            ("actor_name", "VARCHAR(255)"),
            ("actor_identity_type", "VARCHAR(30)"),
            ("actor_role", "VARCHAR(100)"),
            ("actor_department", "VARCHAR(120)"),
            ("action_label", "VARCHAR(160)"),
            ("category", "VARCHAR(50) DEFAULT 'USER_MANAGEMENT'"),
            ("resource_name", "VARCHAR(255)"),
            ("description", "TEXT"),
            ("device_info", "VARCHAR(255)"),
            ("source_app", "VARCHAR(40)"),
            ("request_id", "VARCHAR(64)"),
            ("endpoint", "VARCHAR(255)"),
            ("http_method", "VARCHAR(16)"),
            ("failure_reason", "VARCHAR(500)"),
            ("severity", "VARCHAR(20) DEFAULT 'INFO'"),
            ("metadata_json", "JSONB"),
            ("prev_hash", "VARCHAR(64)"),
            ("event_hash", "VARCHAR(64)"),
        ],
        "maintenance_records": [
            ("company_id", "INTEGER"),
            ("driver_id", "INTEGER"),
            ("trip_id", "INTEGER"),
            ("expense_id", "INTEGER"),
            ("vendor_id", "INTEGER"),
            ("breakdown_ticket_id", "INTEGER"),
            ("description", "TEXT"),
            ("notes", "TEXT"),
            ("odometer", "DOUBLE PRECISION"),
            ("cost", "DOUBLE PRECISION"),
            ("parts_cost", "DOUBLE PRECISION DEFAULT 0.0"),
            ("labour_cost", "DOUBLE PRECISION DEFAULT 0.0"),
            ("other_cost", "DOUBLE PRECISION DEFAULT 0.0"),
            ("service_type", "VARCHAR(100)"),
            ("priority", "VARCHAR(20) DEFAULT 'MEDIUM'"),
            ("invoice_number", "VARCHAR(120)"),
            ("started_date", "TIMESTAMP WITH TIME ZONE"),
            ("downtime_hours", "DOUBLE PRECISION"),
            ("next_service_due_km", "DOUBLE PRECISION"),
            ("next_service_due_date", "TIMESTAMP WITH TIME ZONE"),
            ("created_by", "VARCHAR(100)"),
            ("updated_by", "VARCHAR(100)"),
            ("created_at", "TIMESTAMP WITH TIME ZONE DEFAULT NOW()"),
            ("updated_at", "TIMESTAMP WITH TIME ZONE DEFAULT NOW()"),
        ],
    }
    
    from sqlalchemy.exc import ProgrammingError
    
    try:
        # Ensure IAM RBAC tables exist safely on Render startup before column patches
        iam_ddls = [
            """CREATE TABLE IF NOT EXISTS departments (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                name VARCHAR(120) NOT NULL,
                code VARCHAR(60) NOT NULL,
                description TEXT,
                is_system BOOLEAN NOT NULL DEFAULT FALSE,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                CONSTRAINT uq_departments_company_code UNIQUE (company_id, code)
            )""",
            """CREATE TABLE IF NOT EXISTS rbac_permissions (
                id SERIAL PRIMARY KEY,
                code VARCHAR(100) NOT NULL UNIQUE,
                module VARCHAR(60) NOT NULL,
                action VARCHAR(40) NOT NULL,
                label VARCHAR(120) NOT NULL,
                description TEXT,
                is_sensitive BOOLEAN NOT NULL DEFAULT FALSE
            )""",
            """CREATE TABLE IF NOT EXISTS tenant_roles (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                name VARCHAR(120) NOT NULL,
                code VARCHAR(80) NOT NULL,
                description TEXT,
                department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
                is_system BOOLEAN NOT NULL DEFAULT FALSE,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                hierarchy_level INTEGER NOT NULL DEFAULT 50,
                created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                CONSTRAINT uq_tenant_roles_company_code UNIQUE (company_id, code)
            )""",
            """CREATE TABLE IF NOT EXISTS tenant_role_permissions (
                role_id INTEGER NOT NULL REFERENCES tenant_roles(id) ON DELETE CASCADE,
                permission_id INTEGER NOT NULL REFERENCES rbac_permissions(id) ON DELETE CASCADE,
                granted_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                granted_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                PRIMARY KEY (role_id, permission_id)
            )""",
            """CREATE TABLE IF NOT EXISTS user_role_assignments (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                role_id INTEGER NOT NULL REFERENCES tenant_roles(id) ON DELETE CASCADE,
                company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                assigned_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                assigned_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                CONSTRAINT uq_user_role_assignments UNIQUE (user_id, role_id)
            )""",
            """CREATE TABLE IF NOT EXISTS user_permission_overrides (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                permission_id INTEGER NOT NULL REFERENCES rbac_permissions(id) ON DELETE CASCADE,
                company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                effect VARCHAR(10) NOT NULL,
                reason VARCHAR(255),
                updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                CONSTRAINT uq_user_permission_override UNIQUE (user_id, permission_id)
            )""",
            """CREATE TABLE IF NOT EXISTS user_invitations (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                full_name VARCHAR(255) NOT NULL,
                email VARCHAR(255) NOT NULL,
                phone_number VARCHAR(20) NOT NULL,
                department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
                role_id INTEGER REFERENCES tenant_roles(id) ON DELETE SET NULL,
                allowed_platforms JSONB NOT NULL DEFAULT '["OWNER_WEB"]'::jsonb,
                reporting_manager_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                account_start_date DATE,
                token_hash VARCHAR(128) NOT NULL UNIQUE,
                qr_token_hash VARCHAR(128),
                qr_expires_at TIMESTAMP WITH TIME ZONE,
                status VARCHAR(30) NOT NULL DEFAULT 'PENDING',
                expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
                used_at TIMESTAMP WITH TIME ZONE,
                revoked_at TIMESTAMP WITH TIME ZONE,
                created_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                invited_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                resend_count INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )""",
            """CREATE TABLE IF NOT EXISTS iam_audit_logs (
                id SERIAL PRIMARY KEY,
                event_uuid VARCHAR(36),
                company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                actor_email VARCHAR(255),
                actor_name VARCHAR(255),
                actor_identity_type VARCHAR(30),
                actor_role VARCHAR(100),
                actor_department VARCHAR(120),
                target_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                action VARCHAR(100) NOT NULL,
                action_label VARCHAR(160),
                category VARCHAR(50) NOT NULL DEFAULT 'USER_MANAGEMENT',
                resource_type VARCHAR(80) NOT NULL,
                resource_id VARCHAR(80),
                resource_name VARCHAR(255),
                description TEXT,
                previous_value JSONB,
                new_value JSONB,
                ip_address VARCHAR(64),
                user_agent VARCHAR(255),
                device_info VARCHAR(255),
                source_app VARCHAR(40),
                request_id VARCHAR(64),
                endpoint VARCHAR(255),
                http_method VARCHAR(16),
                result VARCHAR(20) NOT NULL DEFAULT 'SUCCESS',
                failure_reason VARCHAR(500),
                severity VARCHAR(20) NOT NULL DEFAULT 'INFO',
                metadata_json JSONB,
                prev_hash VARCHAR(64),
                event_hash VARCHAR(64),
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )""",
            """CREATE TABLE IF NOT EXISTS audit_security_alerts (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                rule_code VARCHAR(80) NOT NULL,
                severity VARCHAR(20) NOT NULL DEFAULT 'MEDIUM',
                status VARCHAR(24) NOT NULL DEFAULT 'OPEN',
                title VARCHAR(200) NOT NULL,
                description TEXT NOT NULL,
                actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                actor_email VARCHAR(255),
                actor_name VARCHAR(255),
                ip_address VARCHAR(64),
                source_app VARCHAR(40),
                occurrence_count INTEGER NOT NULL DEFAULT 1,
                related_event_ids JSONB,
                detection_metadata JSONB,
                first_seen_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                last_seen_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                reviewed_at TIMESTAMP WITH TIME ZONE,
                resolution_notes TEXT,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )""",
            """CREATE TABLE IF NOT EXISTS audit_retention_policies (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL UNIQUE REFERENCES companies(id) ON DELETE CASCADE,
                hot_retention_days INTEGER NOT NULL DEFAULT 365,
                archive_retention_days INTEGER NOT NULL DEFAULT 2555,
                auto_archive_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                brute_force_threshold INTEGER NOT NULL DEFAULT 5,
                forbidden_burst_threshold INTEGER NOT NULL DEFAULT 5,
                window_minutes INTEGER NOT NULL DEFAULT 15,
                last_archived_before TIMESTAMP WITH TIME ZONE,
                last_integrity_check_at TIMESTAMP WITH TIME ZONE,
                last_integrity_status VARCHAR(40),
                updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )""",
            """CREATE TABLE IF NOT EXISTS saved_report_configs (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                name VARCHAR(200) NOT NULL,
                template_code VARCHAR(80) NOT NULL,
                category VARCHAR(60) NOT NULL DEFAULT 'EXECUTIVE',
                description TEXT,
                filters_json JSONB,
                metrics_json JSONB,
                grouping VARCHAR(60),
                sorting_json JSONB,
                created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )""",
            """CREATE TABLE IF NOT EXISTS scheduled_reports (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                name VARCHAR(200) NOT NULL,
                template_code VARCHAR(80) NOT NULL,
                category VARCHAR(60) NOT NULL DEFAULT 'EXECUTIVE',
                frequency VARCHAR(24) NOT NULL DEFAULT 'WEEKLY',
                cron_expression VARCHAR(100),
                day_of_week INTEGER,
                day_of_month INTEGER,
                run_hour INTEGER NOT NULL DEFAULT 8,
                run_minute INTEGER NOT NULL DEFAULT 0,
                timezone_name VARCHAR(64) NOT NULL DEFAULT 'Asia/Kolkata',
                file_format VARCHAR(16) NOT NULL DEFAULT 'PDF',
                recipients_json JSONB,
                filters_json JSONB,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                next_run_at TIMESTAMP WITH TIME ZONE,
                last_run_at TIMESTAMP WITH TIME ZONE,
                last_status VARCHAR(30),
                last_error VARCHAR(500),
                created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )""",
            """CREATE TABLE IF NOT EXISTS generated_reports (
                id SERIAL PRIMARY KEY,
                report_uid VARCHAR(40) NOT NULL UNIQUE,
                company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                config_id INTEGER REFERENCES saved_report_configs(id) ON DELETE SET NULL,
                schedule_id INTEGER REFERENCES scheduled_reports(id) ON DELETE SET NULL,
                report_name VARCHAR(220) NOT NULL,
                template_code VARCHAR(80) NOT NULL,
                category VARCHAR(60) NOT NULL DEFAULT 'EXECUTIVE',
                generated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                generated_by_name VARCHAR(200),
                period_start VARCHAR(40),
                period_end VARCHAR(40),
                filters_json JSONB,
                file_format VARCHAR(16) NOT NULL DEFAULT 'PDF',
                file_name VARCHAR(255) NOT NULL,
                storage_path VARCHAR(500),
                file_content_b64 TEXT,
                file_size_bytes INTEGER NOT NULL DEFAULT 0,
                row_count INTEGER NOT NULL DEFAULT 0,
                summary_json JSONB,
                status VARCHAR(24) NOT NULL DEFAULT 'COMPLETED',
                error_message VARCHAR(500),
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
            )""",
            """CREATE TABLE IF NOT EXISTS report_delivery_logs (
                id SERIAL PRIMARY KEY,
                company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                schedule_id INTEGER NOT NULL REFERENCES scheduled_reports(id) ON DELETE CASCADE,
                report_id INTEGER REFERENCES generated_reports(id) ON DELETE SET NULL,
                scheduled_window_key VARCHAR(80) NOT NULL,
                status VARCHAR(24) NOT NULL DEFAULT 'SUCCESS',
                recipients_json JSONB,
                error_message VARCHAR(500),
                delivered_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                CONSTRAINT uq_report_delivery_window UNIQUE (schedule_id, scheduled_window_key)
            )""",
        ]
        for ddl in iam_ddls:
            try:
                await session.execute(text(ddl))
                await session.commit()
            except Exception as iam_err:
                await session.rollback()
                logger.warning(f"Notice on IAM table check: {iam_err}")

        # Ensure permit_entities table exists (execute each statement individually)
        try:
            await session.execute(text("""
                CREATE TABLE IF NOT EXISTS permit_entities (
                    id SERIAL PRIMARY KEY,
                    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                    name VARCHAR(255) NOT NULL,
                    entity_type VARCHAR(100) NOT NULL DEFAULT 'Company',
                    registration_number VARCHAR(100),
                    description VARCHAR(500),
                    contact_person VARCHAR(255),
                    contact_number VARCHAR(50),
                    address VARCHAR(500),
                    expiry_date VARCHAR(50),
                    status VARCHAR(50) NOT NULL DEFAULT 'ACTIVE',
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                )
            """))
            await session.commit()
        except Exception as pe_err:
            await session.rollback()
            logger.warning(f"Notice on permit_entities table check: {pe_err}")

        try:
            await session.execute(text("CREATE INDEX IF NOT EXISTS ix_permit_entities_company_id ON permit_entities(company_id)"))
            await session.commit()
        except Exception as idx_err:
            await session.rollback()
            logger.warning(f"Notice on permit_entities index check: {idx_err}")

        try:
            await session.execute(text("""
                CREATE TABLE IF NOT EXISTS company_intelligence_configs (
                    id SERIAL PRIMARY KEY,
                    company_id INTEGER NOT NULL UNIQUE REFERENCES companies(id) ON DELETE CASCADE,
                    take_margin_pct FLOAT NOT NULL DEFAULT 15.0,
                    review_margin_pct FLOAT NOT NULL DEFAULT 5.0,
                    target_margin_pct FLOAT NOT NULL DEFAULT 10.0,
                    default_fuel_efficiency_kmpl FLOAT NOT NULL DEFAULT 4.0,
                    default_fuel_price_per_liter FLOAT NOT NULL DEFAULT 100.0,
                    default_toll_rate_per_km FLOAT NOT NULL DEFAULT 2.5,
                    default_operating_cost_per_km FLOAT NOT NULL DEFAULT 5.0,
                    default_driver_cost_per_day FLOAT NOT NULL DEFAULT 1500.0,
                    default_avg_speed_kmph FLOAT NOT NULL DEFAULT 45.0,
                    fuel_variance_warning_pct FLOAT NOT NULL DEFAULT 8.0,
                    fuel_variance_critical_pct FLOAT NOT NULL DEFAULT 15.0,
                    duration_variance_warning_pct FLOAT NOT NULL DEFAULT 15.0,
                    duration_variance_critical_pct FLOAT NOT NULL DEFAULT 30.0,
                    distance_variance_warning_pct FLOAT NOT NULL DEFAULT 10.0,
                    cost_variance_warning_pct FLOAT NOT NULL DEFAULT 10.0,
                    profit_erosion_warning_pct FLOAT NOT NULL DEFAULT 20.0,
                    profit_erosion_critical_pct FLOAT NOT NULL DEFAULT 50.0,
                    enable_empty_return_analysis BOOLEAN NOT NULL DEFAULT TRUE,
                    enable_compliance_hard_block BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
                )
            """))
            await session.commit()
        except Exception as ci_err:
            await session.rollback()
            logger.warning(f"Notice on company_intelligence_configs check: {ci_err}")

        # Ensure Financial & Payment Domain tables exist
        financial_tables = [
            ("vendors", """
                CREATE TABLE IF NOT EXISTS vendors (
                    id SERIAL PRIMARY KEY,
                    business_id VARCHAR(64) UNIQUE NOT NULL,
                    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                    legal_name VARCHAR(255) NOT NULL,
                    display_name VARCHAR(255) NOT NULL,
                    category VARCHAR(50) NOT NULL DEFAULT 'OTHER',
                    contact_person VARCHAR(100),
                    mobile_number VARCHAR(32),
                    email VARCHAR(150),
                    business_address TEXT,
                    city VARCHAR(100),
                    state VARCHAR(100),
                    pincode VARCHAR(20),
                    gstin VARCHAR(32),
                    pan VARCHAR(32),
                    bank_account_holder VARCHAR(200),
                    bank_account_number VARCHAR(255),
                    bank_name VARCHAR(100),
                    bank_ifsc VARCHAR(32),
                    upi_id VARCHAR(100),
                    kyc_status VARCHAR(50) NOT NULL DEFAULT 'DRAFT',
                    kyc_verified_at TIMESTAMP WITH TIME ZONE,
                    kyc_verified_by VARCHAR(100),
                    kyc_rejection_reason TEXT,
                    kyc_documents JSONB DEFAULT '{}'::jsonb,
                    notes TEXT,
                    is_active BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                )
            """),
            ("payout_requests", """
                CREATE TABLE IF NOT EXISTS payout_requests (
                    id SERIAL PRIMARY KEY,
                    business_id VARCHAR(64) UNIQUE NOT NULL,
                    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                    request_type VARCHAR(50) NOT NULL,
                    recipient_type VARCHAR(50) NOT NULL,
                    recipient_name VARCHAR(200) NOT NULL,
                    recipient_id INTEGER,
                    driver_id INTEGER REFERENCES drivers(id) ON DELETE SET NULL,
                    vendor_id INTEGER REFERENCES vendors(id) ON DELETE SET NULL,
                    expense_id INTEGER REFERENCES expenses(id) ON DELETE SET NULL,
                    trip_id INTEGER REFERENCES trips(id) ON DELETE SET NULL,
                    vehicle_id INTEGER REFERENCES vehicles(id) ON DELETE SET NULL,
                    amount NUMERIC(14, 2) NOT NULL,
                    proposed_payment_method VARCHAR(50) NOT NULL DEFAULT 'UPI',
                    priority VARCHAR(20) NOT NULL DEFAULT 'NORMAL',
                    status VARCHAR(30) NOT NULL DEFAULT 'PENDING',
                    requested_by VARCHAR(100) NOT NULL,
                    requested_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    reviewed_by VARCHAR(100),
                    reviewed_at TIMESTAMP WITH TIME ZONE,
                    reviewer_remarks TEXT,
                    rejection_reason TEXT,
                    created_transaction_id INTEGER,
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                )
            """),
            ("driver_advances", """
                CREATE TABLE IF NOT EXISTS driver_advances (
                    id SERIAL PRIMARY KEY,
                    business_id VARCHAR(64) UNIQUE NOT NULL,
                    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                    driver_id INTEGER NOT NULL REFERENCES drivers(id) ON DELETE CASCADE,
                    vehicle_id INTEGER REFERENCES vehicles(id) ON DELETE SET NULL,
                    trip_id INTEGER REFERENCES trips(id) ON DELETE SET NULL,
                    amount NUMERIC(14, 2) NOT NULL,
                    purpose VARCHAR(50) NOT NULL DEFAULT 'TRIP_EXPENSES',
                    disbursed_amount NUMERIC(14, 2) NOT NULL DEFAULT 0.00,
                    settled_amount NUMERIC(14, 2) NOT NULL DEFAULT 0.00,
                    remaining_balance NUMERIC(14, 2) NOT NULL DEFAULT 0.00,
                    payment_method VARCHAR(50) NOT NULL DEFAULT 'CASH',
                    payment_reference VARCHAR(200),
                    status VARCHAR(50) NOT NULL DEFAULT 'PENDING',
                    expected_settlement_date TIMESTAMP WITH TIME ZONE,
                    issued_by VARCHAR(100) NOT NULL,
                    approved_by VARCHAR(100),
                    disbursed_at TIMESTAMP WITH TIME ZONE,
                    settled_at TIMESTAMP WITH TIME ZONE,
                    remarks TEXT,
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                )
            """),
            ("payment_transactions", """
                CREATE TABLE IF NOT EXISTS payment_transactions (
                    id SERIAL PRIMARY KEY,
                    business_id VARCHAR(64) UNIQUE NOT NULL,
                    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                    transaction_type VARCHAR(50) NOT NULL,
                    recipient_type VARCHAR(50) NOT NULL,
                    recipient_name VARCHAR(200) NOT NULL,
                    recipient_id INTEGER,
                    driver_id INTEGER REFERENCES drivers(id) ON DELETE SET NULL,
                    vendor_id INTEGER REFERENCES vendors(id) ON DELETE SET NULL,
                    vehicle_id INTEGER REFERENCES vehicles(id) ON DELETE SET NULL,
                    trip_id INTEGER REFERENCES trips(id) ON DELETE SET NULL,
                    expense_id INTEGER REFERENCES expenses(id) ON DELETE SET NULL,
                    advance_id INTEGER,
                    payout_request_id INTEGER,
                    gross_amount NUMERIC(14, 2) NOT NULL,
                    deductions NUMERIC(14, 2) NOT NULL DEFAULT 0.00,
                    adjustments NUMERIC(14, 2) NOT NULL DEFAULT 0.00,
                    net_amount NUMERIC(14, 2) NOT NULL,
                    currency VARCHAR(10) NOT NULL DEFAULT 'INR',
                    payment_method VARCHAR(50) NOT NULL DEFAULT 'UPI',
                    payment_reference VARCHAR(200),
                    method_details JSONB DEFAULT '{}'::jsonb,
                    status VARCHAR(50) NOT NULL DEFAULT 'CREATED',
                    reconciliation_status VARCHAR(50) NOT NULL DEFAULT 'UNRECONCILED',
                    proof_status VARCHAR(50) NOT NULL DEFAULT 'PENDING_UPLOAD',
                    transaction_date TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                    initiated_by VARCHAR(100) NOT NULL,
                    approved_by VARCHAR(100),
                    approved_at TIMESTAMP WITH TIME ZONE,
                    executed_at TIMESTAMP WITH TIME ZONE,
                    failure_reason TEXT,
                    remarks TEXT,
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                )
            """),
            ("payment_proof_documents", """
                CREATE TABLE IF NOT EXISTS payment_proof_documents (
                    id SERIAL PRIMARY KEY,
                    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                    transaction_id INTEGER REFERENCES payment_transactions(id) ON DELETE CASCADE,
                    payout_request_id INTEGER REFERENCES payout_requests(id) ON DELETE SET NULL,
                    payment_method VARCHAR(50) NOT NULL,
                    document_name VARCHAR(255) NOT NULL,
                    file_url TEXT NOT NULL,
                    storage_reference TEXT NOT NULL,
                    mime_type VARCHAR(100) NOT NULL,
                    file_size_bytes INTEGER NOT NULL DEFAULT 0,
                    uploaded_by VARCHAR(100) NOT NULL,
                    verification_status VARCHAR(50) NOT NULL DEFAULT 'PENDING_VERIFICATION',
                    verified_by VARCHAR(100),
                    verified_at TIMESTAMP WITH TIME ZONE,
                    verification_remarks TEXT,
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                )
            """),
            ("reconciliation_records", """
                CREATE TABLE IF NOT EXISTS reconciliation_records (
                    id SERIAL PRIMARY KEY,
                    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                    batch_id VARCHAR(64) NOT NULL,
                    external_reference VARCHAR(200) NOT NULL,
                    statement_date TIMESTAMP WITH TIME ZONE NOT NULL,
                    amount NUMERIC(14, 2) NOT NULL,
                    entry_type VARCHAR(20) NOT NULL,
                    description TEXT,
                    matched_transaction_id INTEGER REFERENCES payment_transactions(id) ON DELETE SET NULL,
                    match_status VARCHAR(50) NOT NULL DEFAULT 'UNRECONCILED',
                    discrepancy_reason TEXT,
                    reconciled_by VARCHAR(100),
                    reconciled_at TIMESTAMP WITH TIME ZONE,
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                )
            """),
            ("financial_ledger_entries", """
                CREATE TABLE IF NOT EXISTS financial_ledger_entries (
                    id SERIAL PRIMARY KEY,
                    entry_id VARCHAR(64) UNIQUE NOT NULL,
                    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                    transaction_id INTEGER REFERENCES payment_transactions(id) ON DELETE SET NULL,
                    account_code VARCHAR(50) NOT NULL,
                    account_name VARCHAR(150) NOT NULL,
                    debit_amount NUMERIC(14, 2) NOT NULL DEFAULT 0.00,
                    credit_amount NUMERIC(14, 2) NOT NULL DEFAULT 0.00,
                    description TEXT,
                    is_reversal BOOLEAN NOT NULL DEFAULT FALSE,
                    reversal_of_id INTEGER,
                    posted_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
                )
            """),
            ("spare_parts", """
                CREATE TABLE IF NOT EXISTS spare_parts (
                    id SERIAL PRIMARY KEY,
                    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                    sku VARCHAR(100) NOT NULL,
                    name VARCHAR(255) NOT NULL,
                    category VARCHAR(80) NOT NULL DEFAULT 'GENERAL',
                    unit VARCHAR(30) NOT NULL DEFAULT 'PCS',
                    current_stock DOUBLE PRECISION NOT NULL DEFAULT 0.0,
                    reorder_level DOUBLE PRECISION NOT NULL DEFAULT 5.0,
                    min_stock DOUBLE PRECISION NOT NULL DEFAULT 2.0,
                    unit_cost DOUBLE PRECISION NOT NULL DEFAULT 0.0,
                    supplier_name VARCHAR(255),
                    vendor_id INTEGER REFERENCES vendors(id) ON DELETE SET NULL,
                    warehouse_location VARCHAR(150),
                    compatible_models JSONB DEFAULT '[]'::jsonb,
                    notes TEXT,
                    is_active BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
                )
            """),
            ("spare_part_movements", """
                CREATE TABLE IF NOT EXISTS spare_part_movements (
                    id SERIAL PRIMARY KEY,
                    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                    spare_part_id INTEGER NOT NULL REFERENCES spare_parts(id) ON DELETE CASCADE,
                    movement_type VARCHAR(40) NOT NULL,
                    quantity_delta DOUBLE PRECISION NOT NULL,
                    previous_stock DOUBLE PRECISION NOT NULL,
                    new_stock DOUBLE PRECISION NOT NULL,
                    unit_cost DOUBLE PRECISION,
                    reference_type VARCHAR(50),
                    reference_id INTEGER,
                    vehicle_id INTEGER REFERENCES vehicles(id) ON DELETE SET NULL,
                    notes TEXT,
                    performed_by VARCHAR(120),
                    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
                )
            """),
            ("maintenance_parts", """
                CREATE TABLE IF NOT EXISTS maintenance_parts (
                    id SERIAL PRIMARY KEY,
                    maintenance_record_id INTEGER NOT NULL REFERENCES maintenance_records(id) ON DELETE CASCADE,
                    spare_part_id INTEGER REFERENCES spare_parts(id) ON DELETE SET NULL,
                    stock_deducted BOOLEAN NOT NULL DEFAULT FALSE,
                    name VARCHAR(255) NOT NULL,
                    part_number VARCHAR(255),
                    quantity INTEGER NOT NULL DEFAULT 1,
                    unit_cost DOUBLE PRECISION NOT NULL DEFAULT 0.0,
                    total_cost DOUBLE PRECISION NOT NULL DEFAULT 0.0
                )
            """),
            ("maintenance_labour", """
                CREATE TABLE IF NOT EXISTS maintenance_labour (
                    id SERIAL PRIMARY KEY,
                    maintenance_record_id INTEGER NOT NULL REFERENCES maintenance_records(id) ON DELETE CASCADE,
                    description VARCHAR(255) NOT NULL,
                    hours DOUBLE PRECISION NOT NULL DEFAULT 1.0,
                    hourly_rate DOUBLE PRECISION NOT NULL DEFAULT 0.0,
                    total_cost DOUBLE PRECISION NOT NULL DEFAULT 0.0
                )
            """),
            ("maintenance_documents", """
                CREATE TABLE IF NOT EXISTS maintenance_documents (
                    id SERIAL PRIMARY KEY,
                    maintenance_record_id INTEGER NOT NULL REFERENCES maintenance_records(id) ON DELETE CASCADE,
                    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE
                )
            """),
            ("maintenance_schedules", """
                CREATE TABLE IF NOT EXISTS maintenance_schedules (
                    id SERIAL PRIMARY KEY,
                    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
                    title VARCHAR(255) NOT NULL,
                    service_type VARCHAR(100) NOT NULL DEFAULT 'PREVENTIVE_SERVICE',
                    interval_km DOUBLE PRECISION,
                    interval_days INTEGER,
                    last_performed_odometer DOUBLE PRECISION,
                    last_performed_date TIMESTAMP WITH TIME ZONE,
                    next_due_odometer DOUBLE PRECISION,
                    next_due_date TIMESTAMP WITH TIME ZONE,
                    estimated_cost DOUBLE PRECISION,
                    reminder_km_before DOUBLE PRECISION NOT NULL DEFAULT 500.0,
                    reminder_days_before INTEGER NOT NULL DEFAULT 7,
                    is_active BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
                )
            """),
            ("breakdown_tickets", """
                CREATE TABLE IF NOT EXISTS breakdown_tickets (
                    id SERIAL PRIMARY KEY,
                    business_id VARCHAR(64) UNIQUE NOT NULL,
                    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
                    driver_id INTEGER REFERENCES drivers(id) ON DELETE SET NULL,
                    trip_id INTEGER REFERENCES trips(id) ON DELETE SET NULL,
                    title VARCHAR(255) NOT NULL,
                    description TEXT NOT NULL,
                    severity VARCHAR(30) NOT NULL DEFAULT 'HIGH',
                    status VARCHAR(40) NOT NULL DEFAULT 'REPORTED',
                    latitude DOUBLE PRECISION,
                    longitude DOUBLE PRECISION,
                    location_text VARCHAR(255),
                    odometer DOUBLE PRECISION,
                    photo_urls JSONB DEFAULT '[]'::jsonb,
                    assigned_mechanic VARCHAR(255),
                    assigned_vendor_id INTEGER REFERENCES vendors(id) ON DELETE SET NULL,
                    maintenance_record_id INTEGER REFERENCES maintenance_records(id) ON DELETE SET NULL,
                    resolution_notes TEXT,
                    estimated_cost DOUBLE PRECISION,
                    reported_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                    acknowledged_at TIMESTAMP WITH TIME ZONE,
                    resolved_at TIMESTAMP WITH TIME ZONE,
                    closed_at TIMESTAMP WITH TIME ZONE,
                    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
                )
            """),
            ("maintenance_audit_logs", """
                CREATE TABLE IF NOT EXISTS maintenance_audit_logs (
                    id SERIAL PRIMARY KEY,
                    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                    maintenance_record_id INTEGER,
                    breakdown_ticket_id INTEGER,
                    actor VARCHAR(120) NOT NULL,
                    action VARCHAR(80) NOT NULL,
                    previous_status VARCHAR(50),
                    new_status VARCHAR(50),
                    notes TEXT,
                    timestamp TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
                )
            """),
            ("document_expiry_configs", """
                CREATE TABLE IF NOT EXISTS document_expiry_configs (
                    id SERIAL PRIMARY KEY,
                    company_id INTEGER UNIQUE NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                    reminder_days JSONB NOT NULL DEFAULT '[30, 15, 7, 1, 0]'::jsonb,
                    auto_notify_driver BOOLEAN NOT NULL DEFAULT TRUE,
                    auto_notify_owner BOOLEAN NOT NULL DEFAULT TRUE,
                    updated_by VARCHAR(255),
                    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
                )
            """),
            ("geocode_cache", """
                CREATE TABLE IF NOT EXISTS geocode_cache (
                    id SERIAL PRIMARY KEY,
                    lat_grid DOUBLE PRECISION NOT NULL,
                    lng_grid DOUBLE PRECISION NOT NULL,
                    formatted_address VARCHAR(500),
                    city VARCHAR(150),
                    state VARCHAR(150),
                    provider VARCHAR(50) NOT NULL DEFAULT 'google',
                    raw_payload JSONB,
                    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
                )
            """),
            ("document_expiry_alerts", """
                CREATE TABLE IF NOT EXISTS document_expiry_alerts (
                    id SERIAL PRIMARY KEY,
                    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                    document_id VARCHAR(120),
                    target_type VARCHAR(50),
                    target_id VARCHAR(100),
                    category VARCHAR(100) NOT NULL,
                    expiry_date VARCHAR(50) NOT NULL,
                    threshold_days INTEGER NOT NULL,
                    status VARCHAR(50) NOT NULL DEFAULT 'EXPIRING_SOON',
                    notified_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                    acknowledged_by VARCHAR(255),
                    acknowledged_at TIMESTAMP WITH TIME ZONE
                )
            """),
        ]

        for tbl_name, ddl in financial_tables:
            try:
                await session.execute(text(ddl))
                await session.commit()
            except Exception as tbl_err:
                await session.rollback()
                logger.warning(f"Notice on financial table {tbl_name} check: {tbl_err}")

        # Create indexes for financial tables
        financial_indexes = [
            "CREATE INDEX IF NOT EXISTS ix_vendors_business_id ON vendors(business_id)",
            "CREATE INDEX IF NOT EXISTS ix_vendors_company_id ON vendors(company_id)",
            "CREATE INDEX IF NOT EXISTS ix_vendors_category ON vendors(category)",
            "CREATE INDEX IF NOT EXISTS ix_vendors_mobile_number ON vendors(mobile_number)",
            "CREATE INDEX IF NOT EXISTS ix_vendors_gstin ON vendors(gstin)",
            "CREATE INDEX IF NOT EXISTS ix_vendors_kyc_status ON vendors(kyc_status)",
            "CREATE INDEX IF NOT EXISTS ix_payout_requests_business_id ON payout_requests(business_id)",
            "CREATE INDEX IF NOT EXISTS ix_payout_requests_company_id ON payout_requests(company_id)",
            "CREATE INDEX IF NOT EXISTS ix_payout_requests_status ON payout_requests(status)",
            "CREATE INDEX IF NOT EXISTS ix_driver_advances_business_id ON driver_advances(business_id)",
            "CREATE INDEX IF NOT EXISTS ix_driver_advances_company_id ON driver_advances(company_id)",
            "CREATE INDEX IF NOT EXISTS ix_driver_advances_driver_id ON driver_advances(driver_id)",
            "CREATE INDEX IF NOT EXISTS ix_driver_advances_status ON driver_advances(status)",
            "CREATE INDEX IF NOT EXISTS ix_payment_transactions_business_id ON payment_transactions(business_id)",
            "CREATE INDEX IF NOT EXISTS ix_payment_transactions_company_id ON payment_transactions(company_id)",
            "CREATE INDEX IF NOT EXISTS ix_payment_transactions_transaction_type ON payment_transactions(transaction_type)",
            "CREATE INDEX IF NOT EXISTS ix_payment_transactions_recipient_type ON payment_transactions(recipient_type)",
            "CREATE INDEX IF NOT EXISTS ix_payment_transactions_driver_id ON payment_transactions(driver_id)",
            "CREATE INDEX IF NOT EXISTS ix_payment_transactions_vendor_id ON payment_transactions(vendor_id)",
            "CREATE INDEX IF NOT EXISTS ix_payment_transactions_status ON payment_transactions(status)",
            "CREATE INDEX IF NOT EXISTS ix_payment_transactions_transaction_date ON payment_transactions(transaction_date)",
            "CREATE INDEX IF NOT EXISTS ix_payment_proof_documents_company_id ON payment_proof_documents(company_id)",
            "CREATE INDEX IF NOT EXISTS ix_payment_proof_documents_transaction_id ON payment_proof_documents(transaction_id)",
            "CREATE INDEX IF NOT EXISTS ix_reconciliation_records_company_id ON reconciliation_records(company_id)",
            "CREATE INDEX IF NOT EXISTS ix_reconciliation_records_batch_id ON reconciliation_records(batch_id)",
            "CREATE INDEX IF NOT EXISTS ix_financial_ledger_entries_entry_id ON financial_ledger_entries(entry_id)",
            "CREATE INDEX IF NOT EXISTS ix_financial_ledger_entries_company_id ON financial_ledger_entries(company_id)",
            "CREATE INDEX IF NOT EXISTS ix_financial_ledger_entries_account_code ON financial_ledger_entries(account_code)",
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_iam_audit_logs_event_uuid ON iam_audit_logs(event_uuid)",
            "CREATE INDEX IF NOT EXISTS ix_iam_audit_logs_company_created ON iam_audit_logs(company_id, created_at)",
            "CREATE INDEX IF NOT EXISTS ix_iam_audit_logs_company_category_created ON iam_audit_logs(company_id, category, created_at)",
            "CREATE INDEX IF NOT EXISTS ix_iam_audit_logs_company_request_id ON iam_audit_logs(company_id, request_id)",
            "CREATE INDEX IF NOT EXISTS ix_iam_audit_logs_company_result_created ON iam_audit_logs(company_id, result, created_at)",
            "CREATE INDEX IF NOT EXISTS ix_audit_security_alerts_company_status ON audit_security_alerts(company_id, status, last_seen_at)",
            "CREATE INDEX IF NOT EXISTS ix_generated_reports_company_created ON generated_reports(company_id, created_at)",
            "CREATE INDEX IF NOT EXISTS ix_scheduled_reports_company_active ON scheduled_reports(company_id, is_active, next_run_at)",
            "CREATE INDEX IF NOT EXISTS ix_trips_company_status_end ON trips(company_id, status, actual_end_time)",
            "CREATE INDEX IF NOT EXISTS ix_expenses_company_status_date ON expenses(company_id, status, expense_date)",
            "CREATE INDEX IF NOT EXISTS ix_payment_tx_company_status_date ON payment_transactions(company_id, status, transaction_date)",
            "CREATE INDEX IF NOT EXISTS ix_fuel_tx_company_ts ON fuel_transactions(company_id, timestamp)",
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_geocode_cache_lat_lng_grid ON geocode_cache(lat_grid, lng_grid)",
            "CREATE INDEX IF NOT EXISTS ix_documents_trip_id ON documents(trip_id)",
            "CREATE INDEX IF NOT EXISTS ix_documents_company_trip_current ON documents(company_id, trip_id, is_current)",
            "CREATE INDEX IF NOT EXISTS ix_vehicles_company_status ON vehicles(company_id, status)",
        ]

        for idx_sql in financial_indexes:
            try:
                await session.execute(text(idx_sql))
                await session.commit()
            except Exception as idx_err:
                await session.rollback()
                logger.warning(f"Notice on financial index: {idx_err}")

        for table, columns in patches.items():
            col_clauses = [f"ADD COLUMN IF NOT EXISTS {col_name} {col_type}" for col_name, col_type in columns]
            query = text(f"ALTER TABLE IF EXISTS {table} {', '.join(col_clauses)}")
            try:
                await session.execute(query)
                await session.commit()
            except ProgrammingError as pe:
                await session.rollback()
                logger.warning(f"⚠️ Could not batch patch {table}: {pe}")
            except Exception as e:
                await session.rollback()
                logger.error(f"❌ Unexpected error patching {table}: {e}")
                
        logger.info("✅ Database schema patcher completed successfully.")
    except Exception as e:
        await session.rollback()
        logger.error(f"❌ Database schema patcher failed during execution: {e}")
        # We do not raise the exception so we don't crash application startup, 
        # but we have logged the full error safely.
