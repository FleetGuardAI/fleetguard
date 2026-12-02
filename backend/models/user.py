"""
FleetGuard — User ORM Model

Represents a platform user belonging to a specific company (tenant).
Users are NOT self-registered — only the COMPANY_ADMIN is created during
company registration. All other users are created by the admin later.
"""

import enum
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Enum, ForeignKey, Integer, JSON, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from typing import Optional, TYPE_CHECKING

from database import Base

if TYPE_CHECKING:
    from models.company import Company


class UserRole(str, enum.Enum):
    """
    Role hierarchy within FleetGuard.

    - SUPER_ADMIN   : Platform-level admin (FleetGuard internal team only).
    - COMPANY_ADMIN : Primary admin of a single company; created at registration.
    - FLEET_MANAGER : Operational user; manages day-to-day fleet activities.
    - DRIVER        : Driver using the mobile app; limited access.
    """

    SUPER_ADMIN = "SUPER_ADMIN"
    COMPANY_ADMIN = "COMPANY_ADMIN"
    FLEET_MANAGER = "FLEET_MANAGER"
    DISPATCHER = "DISPATCHER"
    ACCOUNTANT = "ACCOUNTANT"
    ADMIN = "ADMIN"
    DRIVER = "DRIVER"


class User(Base):
    """
    Platform user model. Every user belongs to exactly one company.

    Login is via mobile_number OR email + password.
    Password is stored as a bcrypt hash — never in plain text.
    """

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    company_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="The company (tenant) this user belongs to"
    )

    full_name: Mapped[str] = mapped_column(
        String(255), nullable=False, comment="User's full display name"
    )
    mobile_number: Mapped[str] = mapped_column(
        String(20), nullable=False, unique=True, index=True,
        comment="Mobile number used for login; globally unique across all tenants"
    )
    email: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, unique=True, index=True,
        comment="Optional email for login; globally unique if provided"
    )

    password_hash: Mapped[str] = mapped_column(
        String(255), nullable=False,
        comment="bcrypt hash of the user's password — NEVER expose in API responses"
    )

    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, native_enum=False, length=50),
        nullable=False,
        default=UserRole.COMPANY_ADMIN,
        comment="Access level / permission role"
    )

    user_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="COMPANY_OWNER",
        index=True,
        comment="Identity classification: PLATFORM_ADMIN, COMPANY_OWNER, COMPANY_EMPLOYEE, DRIVER",
    )
    department_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("departments.id", ondelete="SET NULL", use_alter=True, name="fk_users_department_id"),
        nullable=True,
        index=True,
    )
    primary_role_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("tenant_roles.id", ondelete="SET NULL", use_alter=True, name="fk_users_primary_role_id"),
        nullable=True,
        index=True,
    )
    allowed_platforms: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        default=lambda: ["OWNER_WEB", "OWNER_APP"],
        comment="Authorized platforms: OWNER_WEB, OWNER_APP, DRIVER_APP, API_SERVICE",
    )
    account_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="ACTIVE",
        index=True,
        comment="ACTIVE, INACTIVE, SUSPENDED, PENDING_INVITATION",
    )
    reporting_manager_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL", use_alter=True, name="fk_users_reporting_manager_id"),
        nullable=True,
    )
    account_start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    invited_by: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL", use_alter=True, name="fk_users_invited_by"),
        nullable=True,
    )
    last_login: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    failed_login_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True,
        comment="Soft-disable a user without deleting them"
    )
    fcm_token: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True,
        comment="Firebase Cloud Messaging device token for push notifications"
    )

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

    # --- Relationships ---
    company: Mapped["Company"] = relationship(
        "Company", back_populates="users", lazy="selectin"
    )

    def __repr__(self) -> str:
        return (
            f"<User(id={self.id}, mobile='{self.mobile_number}', "
            f"role={self.role}, active={self.is_active})>"
        )
