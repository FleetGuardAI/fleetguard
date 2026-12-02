"""maintenance documents and expense sync upgrade

Revision ID: e1f2a3b4c5d6
Revises: d0e1f2a3b4c5
Create Date: 2026-12-02 00:01:00.000000

"""
from typing import Sequence, Union
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'e1f2a3b4c5d6'
down_revision: Union[str, None] = 'd0e1f2a3b4c5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Spare Parts & Movements
    op.execute("""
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
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_spare_parts_company_id ON spare_parts(company_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_spare_parts_sku ON spare_parts(sku)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_spare_parts_category ON spare_parts(category)")

    op.execute("""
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
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_spare_part_movements_company_id ON spare_part_movements(company_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_spare_part_movements_part_id ON spare_part_movements(spare_part_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_spare_part_movements_type ON spare_part_movements(movement_type)")

    # 2. Ensure maintenance_records has all required columns (including earlier schema drift)
    op.execute("""
        ALTER TABLE IF EXISTS maintenance_records
        ADD COLUMN IF NOT EXISTS company_id INTEGER REFERENCES companies(id) ON DELETE CASCADE,
        ADD COLUMN IF NOT EXISTS driver_id INTEGER REFERENCES drivers(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS trip_id INTEGER REFERENCES trips(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS expense_id INTEGER REFERENCES expenses(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS vendor_id INTEGER REFERENCES vendors(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS breakdown_ticket_id INTEGER,
        ADD COLUMN IF NOT EXISTS description TEXT,
        ADD COLUMN IF NOT EXISTS notes TEXT,
        ADD COLUMN IF NOT EXISTS odometer DOUBLE PRECISION,
        ADD COLUMN IF NOT EXISTS cost DOUBLE PRECISION,
        ADD COLUMN IF NOT EXISTS parts_cost DOUBLE PRECISION DEFAULT 0.0,
        ADD COLUMN IF NOT EXISTS labour_cost DOUBLE PRECISION DEFAULT 0.0,
        ADD COLUMN IF NOT EXISTS other_cost DOUBLE PRECISION DEFAULT 0.0,
        ADD COLUMN IF NOT EXISTS service_type VARCHAR(100),
        ADD COLUMN IF NOT EXISTS priority VARCHAR(20) NOT NULL DEFAULT 'MEDIUM',
        ADD COLUMN IF NOT EXISTS invoice_number VARCHAR(120),
        ADD COLUMN IF NOT EXISTS started_date TIMESTAMP WITH TIME ZONE,
        ADD COLUMN IF NOT EXISTS downtime_hours DOUBLE PRECISION,
        ADD COLUMN IF NOT EXISTS next_service_due_km DOUBLE PRECISION,
        ADD COLUMN IF NOT EXISTS next_service_due_date TIMESTAMP WITH TIME ZONE,
        ADD COLUMN IF NOT EXISTS created_by VARCHAR(100),
        ADD COLUMN IF NOT EXISTS updated_by VARCHAR(100),
        ADD COLUMN IF NOT EXISTS created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
        ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_maintenance_records_company_id ON maintenance_records(company_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_maintenance_records_driver_id ON maintenance_records(driver_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_maintenance_records_vendor_id ON maintenance_records(vendor_id)")

    # 3. Ensure maintenance child tables exist
    op.execute("""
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
    """)
    op.execute("""
        ALTER TABLE IF EXISTS maintenance_parts
        ADD COLUMN IF NOT EXISTS spare_part_id INTEGER REFERENCES spare_parts(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS stock_deducted BOOLEAN NOT NULL DEFAULT FALSE
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_maintenance_parts_record_id ON maintenance_parts(maintenance_record_id)")

    op.execute("""
        CREATE TABLE IF NOT EXISTS maintenance_labour (
            id SERIAL PRIMARY KEY,
            maintenance_record_id INTEGER NOT NULL REFERENCES maintenance_records(id) ON DELETE CASCADE,
            description VARCHAR(255) NOT NULL,
            hours DOUBLE PRECISION NOT NULL DEFAULT 1.0,
            hourly_rate DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            total_cost DOUBLE PRECISION NOT NULL DEFAULT 0.0
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_maintenance_labour_record_id ON maintenance_labour(maintenance_record_id)")

    op.execute("""
        CREATE TABLE IF NOT EXISTS maintenance_documents (
            id SERIAL PRIMARY KEY,
            maintenance_record_id INTEGER NOT NULL REFERENCES maintenance_records(id) ON DELETE CASCADE,
            document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_maintenance_documents_record_id ON maintenance_documents(maintenance_record_id)")

    # 4. Preventive Maintenance Schedules, Breakdown Tickets & Audit Logs
    op.execute("""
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
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_maintenance_schedules_company_id ON maintenance_schedules(company_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_maintenance_schedules_vehicle_id ON maintenance_schedules(vehicle_id)")

    op.execute("""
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
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_breakdown_tickets_company_id ON breakdown_tickets(company_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_breakdown_tickets_vehicle_id ON breakdown_tickets(vehicle_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_breakdown_tickets_status ON breakdown_tickets(status)")

    op.execute("""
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
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_maintenance_audit_logs_company_id ON maintenance_audit_logs(company_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_maintenance_audit_logs_record_id ON maintenance_audit_logs(maintenance_record_id)")

    # 5. Documents upgrade & Expiry Engine tables
    op.execute("""
        ALTER TABLE IF EXISTS documents
        ADD COLUMN IF NOT EXISTS document_number VARCHAR(150),
        ADD COLUMN IF NOT EXISTS issue_date VARCHAR(50),
        ADD COLUMN IF NOT EXISTS issuing_authority VARCHAR(255),
        ADD COLUMN IF NOT EXISTS is_non_expiring BOOLEAN NOT NULL DEFAULT FALSE,
        ADD COLUMN IF NOT EXISTS non_expiring_justification TEXT,
        ADD COLUMN IF NOT EXISTS non_expiring_authorized_by VARCHAR(255),
        ADD COLUMN IF NOT EXISTS document_metadata JSONB,
        ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1,
        ADD COLUMN IF NOT EXISTS previous_version_id UUID
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_documents_document_number ON documents(document_number)")

    op.execute("""
        CREATE TABLE IF NOT EXISTS document_expiry_configs (
            id SERIAL PRIMARY KEY,
            company_id INTEGER UNIQUE NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
            reminder_days JSONB NOT NULL DEFAULT '[30, 15, 7, 1, 0]'::jsonb,
            auto_notify_driver BOOLEAN NOT NULL DEFAULT TRUE,
            auto_notify_owner BOOLEAN NOT NULL DEFAULT TRUE,
            updated_by VARCHAR(255),
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
        )
    """)

    op.execute("""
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
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_doc_expiry_alerts_company_id ON document_expiry_alerts(company_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_doc_expiry_alerts_doc_id ON document_expiry_alerts(document_id)")

    # 6. Expenses, Notifications & Users sync columns
    op.execute("""
        ALTER TABLE IF EXISTS expenses
        ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(128)
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_expenses_idempotency_key ON expenses(idempotency_key)")

    op.execute("""
        ALTER TABLE IF EXISTS notifications
        ADD COLUMN IF NOT EXISTS reference_type VARCHAR(64),
        ADD COLUMN IF NOT EXISTS reference_id VARCHAR(100),
        ADD COLUMN IF NOT EXISTS action_url VARCHAR(255)
    """)

    op.execute("""
        ALTER TABLE IF EXISTS users
        ADD COLUMN IF NOT EXISTS fcm_token VARCHAR(500)
    """)


def downgrade() -> None:
    pass
