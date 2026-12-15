"""
FleetGuard — 3-Decimal Grid Geocode Cache ORM Model

Caches reverse-geocoding responses keyed by rounded (lat_grid, lng_grid) at
3 decimal places (~110m precision) so discrete operational events at nearby
coordinates never trigger redundant Google Geocoding API calls.
"""

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import DateTime, Float, Index, Integer, JSON, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class GeocodeCache(Base):
    """Persistent reverse-geocoding cache keyed by 3-decimal rounded coordinates."""

    __tablename__ = "geocode_cache"
    __table_args__ = (
        UniqueConstraint("lat_grid", "lng_grid", name="uq_geocode_cache_lat_lng_grid"),
        Index("ix_geocode_cache_lat_lng_grid", "lat_grid", "lng_grid", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    lat_grid: Mapped[float] = mapped_column(Float, nullable=False)
    lng_grid: Mapped[float] = mapped_column(Float, nullable=False)
    formatted_address: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    city: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    state: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    provider: Mapped[str] = mapped_column(String(50), nullable=False, default="google")
    raw_payload: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
