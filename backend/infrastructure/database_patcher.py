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
        ],
        "fuel_logs": [
            ("alert_status", "VARCHAR(50) DEFAULT 'CRITICAL'"),
            ("resolution_notes", "TEXT"),
            ("resolved_by", "VARCHAR(100)"),
            ("resolved_at", "TIMESTAMP WITH TIME ZONE"),
        ],
    }
    
    from sqlalchemy.exc import ProgrammingError
    
    try:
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
            """)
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
