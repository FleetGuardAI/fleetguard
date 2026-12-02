"""
FleetGuard — Pydantic Schemas for System Users, Roles, Permissions, Departments, Invitations & Audit Logs
"""

from datetime import date, datetime
from typing import Any, Optional
from pydantic import BaseModel, Field


class DepartmentCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    code: Optional[str] = Field(None, max_length=60)
    description: Optional[str] = None


class DepartmentUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=120)
    description: Optional[str] = None
    is_active: Optional[bool] = None


class RoleCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    code: Optional[str] = Field(None, max_length=80)
    description: Optional[str] = None
    department_id: Optional[int] = None
    permission_codes: list[str] = Field(default_factory=list)


class RoleUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=120)
    description: Optional[str] = None
    department_id: Optional[int] = None
    is_active: Optional[bool] = None
    permission_codes: Optional[list[str]] = None


class UserUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(None, min_length=2, max_length=255)
    mobile_number: Optional[str] = Field(None, min_length=8, max_length=20)
    email: Optional[str] = None
    department_id: Optional[int] = None
    allowed_platforms: Optional[list[str]] = None
    reporting_manager_id: Optional[int] = None
    account_start_date: Optional[date] = None


class AssignRoleRequest(BaseModel):
    role_id: int
    department_id: Optional[int] = None


class UserPermissionOverrideItem(BaseModel):
    permission_code: str
    effect: str = Field(..., pattern="^(GRANT|DENY|REMOVE)$")
    reason: Optional[str] = None


class UserPermissionsUpdateRequest(BaseModel):
    overrides: list[UserPermissionOverrideItem]


class UserStatusRequest(BaseModel):
    account_status: str = Field(..., pattern="^(ACTIVE|INACTIVE|SUSPENDED)$")
    reason: Optional[str] = None


class InvitationCreateRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=255)
    email: str = Field(..., min_length=5, max_length=255)
    phone_number: str = Field(..., min_length=8, max_length=20)
    department_id: Optional[int] = None
    role_id: int
    allowed_platforms: list[str] = Field(default_factory=lambda: ["OWNER_WEB"])
    account_start_date: Optional[date] = None
    reporting_manager_id: Optional[int] = None
    generate_qr: bool = False
    expires_in_hours: int = Field(default=72, ge=1, le=720)


class InvitationAcceptRequest(BaseModel):
    token: str = Field(..., min_length=16)
    password: str = Field(..., min_length=8, max_length=128)
    full_name: Optional[str] = None
    phone_number: Optional[str] = None


class QrVerifyStaffRequest(BaseModel):
    qr_token: str = Field(..., min_length=16)
    password: Optional[str] = Field(None, min_length=8, max_length=128)


class GenericIamOut(BaseModel):
    message: str
    data: Optional[dict[str, Any]] = None
