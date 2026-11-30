"""
FleetGuard — Permit & License Entity Domain Model

Represents entities (Company, Branch, Transport Office, Business Unit, etc.)
against which permits, licenses, registrations, and regulatory compliance documents are tracked.
"""

from datetime import datetime
from typing import Optional
from sqlalchemy import String, Integer, ForeignKey, func, DateTime, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


class PermitEntity(Base):
    """
    Domain model for entities holding corporate permits and licenses.
    """
    __tablename__ = "permit_entities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, index=True)
    
    company_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="Tenant isolation: the company owning this entity"
    )

    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        doc="Name of the entity, branch, or transport office (e.g. 'North Regional Office')"
    )

    entity_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        default="Company",
        doc="Type of entity: Company, Branch, Transport Office, Business Unit, Other"
    )

    registration_number: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
        doc="Registration number, GSTIN, CIN, or License number"
    )

    description: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
        doc="Description or notes about this entity"
    )

    contact_person: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        doc="Contact person name"
    )

    contact_number: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
        doc="Phone number or mobile contact"
    )

    address: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
        doc="Physical or registered address"
    )

    expiry_date: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
        doc="Expiration date of entity license/permit if applicable (YYYY-MM-DD)"
    )

    status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="ACTIVE",
        doc="Status: ACTIVE, INACTIVE, ARCHIVED"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )
