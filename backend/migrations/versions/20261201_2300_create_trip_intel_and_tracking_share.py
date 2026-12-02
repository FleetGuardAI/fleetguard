"""create trip intelligence config and tracking share token

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
Create Date: 2026-12-01 23:00:00.000000

"""
from typing import Sequence, Union
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'c9d0e1f2a3b4'
down_revision: Union[str, None] = 'b8c9d0e1f2a3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE trips ADD COLUMN IF NOT EXISTS tracking_share_token VARCHAR(64)")
    op.execute("ALTER TABLE trips ADD COLUMN IF NOT EXISTS tracking_share_expires_at TIMESTAMP WITH TIME ZONE")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_trips_tracking_share_token ON trips(tracking_share_token)")

    op.execute("""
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
    """)
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_company_intelligence_configs_company_id "
        "ON company_intelligence_configs(company_id)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_company_intelligence_configs_company_id")
    op.execute("DROP TABLE IF EXISTS company_intelligence_configs")
    op.execute("DROP INDEX IF EXISTS ix_trips_tracking_share_token")
    op.execute("ALTER TABLE trips DROP COLUMN IF EXISTS tracking_share_expires_at")
    op.execute("ALTER TABLE trips DROP COLUMN IF EXISTS tracking_share_token")
