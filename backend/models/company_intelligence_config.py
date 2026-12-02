"""
FleetGuard — Per-Tenant Trip Intelligence Configuration ORM Model
Stores company-level overrides for margin targets, operating cost baselines,
and anomaly detection thresholds.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, func
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class CompanyIntelligenceConfig(Base):
    __tablename__ = "company_intelligence_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )

    # Decision margin thresholds
    take_margin_pct: Mapped[float] = mapped_column(Float, nullable=False, default=15.0)
    review_margin_pct: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    target_margin_pct: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)

    # Operating cost assumption fallbacks
    default_fuel_efficiency_kmpl: Mapped[float] = mapped_column(Float, nullable=False, default=4.0)
    default_fuel_price_per_liter: Mapped[float] = mapped_column(Float, nullable=False, default=100.0)
    default_toll_rate_per_km: Mapped[float] = mapped_column(Float, nullable=False, default=2.5)
    default_operating_cost_per_km: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    default_driver_cost_per_day: Mapped[float] = mapped_column(Float, nullable=False, default=1500.0)
    default_avg_speed_kmph: Mapped[float] = mapped_column(Float, nullable=False, default=45.0)

    # Anomaly & live health thresholds
    fuel_variance_warning_pct: Mapped[float] = mapped_column(Float, nullable=False, default=8.0)
    fuel_variance_critical_pct: Mapped[float] = mapped_column(Float, nullable=False, default=15.0)
    duration_variance_warning_pct: Mapped[float] = mapped_column(Float, nullable=False, default=15.0)
    duration_variance_critical_pct: Mapped[float] = mapped_column(Float, nullable=False, default=30.0)
    distance_variance_warning_pct: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    cost_variance_warning_pct: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    profit_erosion_warning_pct: Mapped[float] = mapped_column(Float, nullable=False, default=20.0)
    profit_erosion_critical_pct: Mapped[float] = mapped_column(Float, nullable=False, default=50.0)

    # Feature flags
    enable_empty_return_analysis: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    enable_compliance_hard_block: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
