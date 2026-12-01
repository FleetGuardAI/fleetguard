"""create payments and settlements tables

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-12-01 01:30:00.000000

"""
from typing import Sequence, Union
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'b8c9d0e1f2a3'
down_revision: Union[str, None] = 'a7b8c9d0e1f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Vendors table & indexes
    op.execute("""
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
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_vendors_business_id ON vendors(business_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_vendors_company_id ON vendors(company_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_vendors_category ON vendors(category)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_vendors_mobile_number ON vendors(mobile_number)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_vendors_gstin ON vendors(gstin)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_vendors_kyc_status ON vendors(kyc_status)")

    # 2. Payout Requests table & indexes
    op.execute("""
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
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_payout_requests_business_id ON payout_requests(business_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_payout_requests_company_id ON payout_requests(company_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_payout_requests_status ON payout_requests(status)")

    # 3. Driver Advances table & indexes
    op.execute("""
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
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_driver_advances_business_id ON driver_advances(business_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_driver_advances_company_id ON driver_advances(company_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_driver_advances_driver_id ON driver_advances(driver_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_driver_advances_status ON driver_advances(status)")

    # 4. Payment Transactions table & indexes
    op.execute("""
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
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_payment_transactions_business_id ON payment_transactions(business_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_payment_transactions_company_id ON payment_transactions(company_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_payment_transactions_transaction_type ON payment_transactions(transaction_type)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_payment_transactions_recipient_type ON payment_transactions(recipient_type)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_payment_transactions_driver_id ON payment_transactions(driver_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_payment_transactions_vendor_id ON payment_transactions(vendor_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_payment_transactions_status ON payment_transactions(status)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_payment_transactions_transaction_date ON payment_transactions(transaction_date)")

    # 5. Payment Proof Documents table & indexes
    op.execute("""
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
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_payment_proof_documents_company_id ON payment_proof_documents(company_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_payment_proof_documents_transaction_id ON payment_proof_documents(transaction_id)")

    # 6. Reconciliation Records table & indexes
    op.execute("""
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
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_reconciliation_records_company_id ON reconciliation_records(company_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_reconciliation_records_batch_id ON reconciliation_records(batch_id)")

    # 7. Financial Ledger Entries table & indexes
    op.execute("""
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
    op.execute("CREATE INDEX IF NOT EXISTS ix_financial_ledger_entries_entry_id ON financial_ledger_entries(entry_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_financial_ledger_entries_company_id ON financial_ledger_entries(company_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_financial_ledger_entries_account_code ON financial_ledger_entries(account_code)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS financial_ledger_entries CASCADE")
    op.execute("DROP TABLE IF EXISTS reconciliation_records CASCADE")
    op.execute("DROP TABLE IF EXISTS payment_proof_documents CASCADE")
    op.execute("DROP TABLE IF EXISTS payment_transactions CASCADE")
    op.execute("DROP TABLE IF EXISTS driver_advances CASCADE")
    op.execute("DROP TABLE IF EXISTS payout_requests CASCADE")
    op.execute("DROP TABLE IF EXISTS vendors CASCADE")
