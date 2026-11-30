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
