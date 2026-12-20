from datetime import datetime
from typing import Literal, Optional, List
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class AdminRoleBase(BaseModel):
    name: str
    description: Optional[str] = None


class AdminRoleResponse(AdminRoleBase):
    id: int
    model_config = ConfigDict(from_attributes=True)


class AdminUserBase(BaseModel):
    full_name: str
    email: EmailStr
    phone: Optional[str] = None
    role_id: int
    is_active: bool = True


class AdminUserCreate(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=255)
    email: EmailStr
    phone: Optional[str] = Field(default=None, max_length=20)
    role: Literal["SUPER_ADMIN", "EMPLOYEE"]
    notes: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("full_name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Full name must be at least 2 characters.")
        return cleaned

    @field_validator("phone")
    @classmethod
    def clean_phone(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None


class AdminUserUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=255)
    phone: Optional[str] = Field(default=None, max_length=20)
    notes: Optional[str] = Field(default=None, max_length=1000)
    role: Optional[Literal["SUPER_ADMIN", "EMPLOYEE"]] = None
    is_active: Optional[bool] = None

    @field_validator("full_name")
    @classmethod
    def clean_name(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Full name must be at least 2 characters.")
        return cleaned


class AdminUserResponse(AdminUserBase):
    id: int
    account_status: str = "ACTIVE"
    notes: Optional[str] = None
    created_by: Optional[int] = None
    created_at: datetime
    last_login: Optional[datetime] = None
    role: Optional[AdminRoleResponse] = None
    permissions: List[str] = Field(default_factory=list)
    model_config = ConfigDict(from_attributes=True)


class AdminAcceptInviteRequest(BaseModel):
    token: str = Field(..., min_length=16, max_length=256)
    password: str = Field(..., min_length=8, max_length=128)
    confirm_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters long.")
        has_upper = any(c.isupper() for c in v)
        has_lower = any(c.islower() for c in v)
        has_digit = any(c.isdigit() for c in v)
        if not (has_upper and has_lower and has_digit):
            raise ValueError("Password must contain uppercase, lowercase, and numeric characters.")
        return v


class AdminLogin(BaseModel):
    email: EmailStr
    password: str


class Token(BaseModel):
    access_token: Optional[str] = None
    token_type: str


class PermissionBase(BaseModel):
    name: str
    description: Optional[str] = None


class PermissionResponse(PermissionBase):
    id: int
    model_config = ConfigDict(from_attributes=True)
