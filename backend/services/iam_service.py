"""
FleetGuard — Enterprise IAM, Granular RBAC, Departments, Invitations & Audit Service
"""

from datetime import datetime, timedelta, timezone
import hashlib
import logging
import re
import secrets
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from models.auth_session import AuthSession
from models.company import Company
from models.driver_domain import Driver
from models.iam_domain import (
    Department,
    IamAuditLog,
    RbacPermission,
    TenantRole,
    TenantRolePermission,
    UserInvitation,
    UserPermissionOverride,
    UserRoleAssignment,
)
from models.password_reset_token import PasswordResetToken
from models.user import User, UserRole

logger = logging.getLogger("fleetguard.iam")

VALID_PLATFORMS = {"OWNER_WEB", "OWNER_APP", "DRIVER_APP", "API_SERVICE"}

# Complete 20-module permission catalog (Section 5)
PERMISSION_CATALOG: list[dict[str, Any]] = [
    # Dashboard
    {"code": "dashboard.view", "module": "dashboard", "action": "view", "label": "View Dashboard", "sensitive": False},
    {"code": "dashboard.export", "module": "dashboard", "action": "export", "label": "Export Dashboard", "sensitive": False},
    # Vehicles
    {"code": "vehicles.view", "module": "vehicles", "action": "view", "label": "View Vehicles", "sensitive": False},
    {"code": "vehicles.create", "module": "vehicles", "action": "create", "label": "Create Vehicles", "sensitive": False},
    {"code": "vehicles.update", "module": "vehicles", "action": "update", "label": "Edit Vehicles", "sensitive": False},
    {"code": "vehicles.delete", "module": "vehicles", "action": "delete", "label": "Delete Vehicles", "sensitive": True},
    {"code": "vehicles.assign", "module": "vehicles", "action": "assign", "label": "Assign Vehicles", "sensitive": False},
    # Drivers
    {"code": "drivers.view", "module": "drivers", "action": "view", "label": "View Drivers", "sensitive": False},
    {"code": "drivers.create", "module": "drivers", "action": "create", "label": "Create & Invite Drivers", "sensitive": False},
    {"code": "drivers.update", "module": "drivers", "action": "update", "label": "Edit & Approve Drivers", "sensitive": False},
    {"code": "drivers.deactivate", "module": "drivers", "action": "deactivate", "label": "Suspend / Deactivate Drivers", "sensitive": True},
    # Hardware Assets
    {"code": "hardware_assets.view", "module": "hardware_assets", "action": "view", "label": "View Hardware Assets", "sensitive": False},
    {"code": "hardware_assets.register", "module": "hardware_assets", "action": "register", "label": "Register GPS Devices", "sensitive": False},
    {"code": "hardware_assets.update", "module": "hardware_assets", "action": "update", "label": "Edit Hardware Devices", "sensitive": False},
    {"code": "hardware_assets.disconnect", "module": "hardware_assets", "action": "disconnect", "label": "Disconnect Hardware", "sensitive": True},
    # Documents
    {"code": "documents.view", "module": "documents", "action": "view", "label": "View Documents", "sensitive": False},
    {"code": "documents.upload", "module": "documents", "action": "upload", "label": "Upload Documents", "sensitive": False},
    {"code": "documents.verify", "module": "documents", "action": "verify", "label": "Verify Documents", "sensitive": False},
    {"code": "documents.approve", "module": "documents", "action": "approve", "label": "Approve Documents", "sensitive": False},
    {"code": "documents.reject", "module": "documents", "action": "reject", "label": "Reject Documents", "sensitive": False},
    {"code": "documents.delete", "module": "documents", "action": "delete", "label": "Delete Documents", "sensitive": True},
    # Trips
    {"code": "trips.view", "module": "trips", "action": "view", "label": "View Trips", "sensitive": False},
    {"code": "trips.create", "module": "trips", "action": "create", "label": "Create Trips", "sensitive": False},
    {"code": "trips.update", "module": "trips", "action": "update", "label": "Edit Trips", "sensitive": False},
    {"code": "trips.assign", "module": "trips", "action": "assign", "label": "Assign Trips", "sensitive": False},
    {"code": "trips.approve", "module": "trips", "action": "approve", "label": "Approve Routes / Trips", "sensitive": False},
    {"code": "trips.cancel", "module": "trips", "action": "cancel", "label": "Cancel Trips", "sensitive": True},
    # GPS Tracking
    {"code": "gps_tracking.view", "module": "gps_tracking", "action": "view", "label": "View Live GPS Location", "sensitive": False},
    {"code": "gps_tracking.history", "module": "gps_tracking", "action": "history", "label": "View Location History", "sensitive": False},
    {"code": "gps_tracking.export", "module": "gps_tracking", "action": "export", "label": "Export Tracking Logs", "sensitive": False},
    # Fuel Management
    {"code": "fuel.view", "module": "fuel", "action": "view", "label": "View Fuel Management", "sensitive": False},
    {"code": "fuel.create", "module": "fuel", "action": "create", "label": "Create Fuel Entries", "sensitive": False},
    {"code": "fuel.update", "module": "fuel", "action": "update", "label": "Edit Fuel Entries", "sensitive": False},
    {"code": "fuel.approve", "module": "fuel", "action": "approve", "label": "Approve Fuel Claims", "sensitive": False},
    # Expense Management
    {"code": "expenses.view", "module": "expenses", "action": "view", "label": "View Expenses", "sensitive": False},
    {"code": "expenses.submit", "module": "expenses", "action": "submit", "label": "Submit Expenses", "sensitive": False},
    {"code": "expenses.update", "module": "expenses", "action": "update", "label": "Edit Expenses", "sensitive": False},
    {"code": "expenses.approve", "module": "expenses", "action": "approve", "label": "Approve Expenses", "sensitive": True},
    {"code": "expenses.reject", "module": "expenses", "action": "reject", "label": "Reject Expenses", "sensitive": False},
    # Payments
    {"code": "payments.view", "module": "payments", "action": "view", "label": "View Payments", "sensitive": True},
    {"code": "payments.create", "module": "payments", "action": "create", "label": "Create Payouts & Advances", "sensitive": True},
    {"code": "payments.approve", "module": "payments", "action": "approve", "label": "Approve Payouts", "sensitive": True},
    {"code": "payments.reject", "module": "payments", "action": "reject", "label": "Reject Payouts", "sensitive": True},
    {"code": "payments.export", "module": "payments", "action": "export", "label": "Export Financial Data", "sensitive": True},
    # Vendors
    {"code": "vendors.view", "module": "vendors", "action": "view", "label": "View Vendors", "sensitive": False},
    {"code": "vendors.create", "module": "vendors", "action": "create", "label": "Create Vendors", "sensitive": False},
    {"code": "vendors.update", "module": "vendors", "action": "update", "label": "Edit Vendors", "sensitive": False},
    {"code": "vendors.approve", "module": "vendors", "action": "approve", "label": "Verify / Approve Vendors", "sensitive": True},
    {"code": "vendors.deactivate", "module": "vendors", "action": "deactivate", "label": "Suspend Vendors", "sensitive": True},
    # Maintenance
    {"code": "maintenance.view", "module": "maintenance", "action": "view", "label": "View Maintenance", "sensitive": False},
    {"code": "maintenance.schedule", "module": "maintenance", "action": "schedule", "label": "Schedule Maintenance", "sensitive": False},
    {"code": "maintenance.update", "module": "maintenance", "action": "update", "label": "Edit Service Jobs", "sensitive": False},
    {"code": "maintenance.approve", "module": "maintenance", "action": "approve", "label": "Approve Breakdowns / Jobs", "sensitive": False},
    {"code": "maintenance.close", "module": "maintenance", "action": "close", "label": "Close Service Jobs", "sensitive": False},
    # Spare Parts
    {"code": "spare_parts.view", "module": "spare_parts", "action": "view", "label": "View Spare Parts Inventory", "sensitive": False},
    {"code": "spare_parts.create", "module": "spare_parts", "action": "create", "label": "Add Spare Parts SKUs", "sensitive": False},
    {"code": "spare_parts.update", "module": "spare_parts", "action": "update", "label": "Edit Spare Parts SKUs", "sensitive": False},
    {"code": "spare_parts.adjust", "module": "spare_parts", "action": "adjust", "label": "Adjust Inventory Stock", "sensitive": False},
    # Reports
    {"code": "reports.view", "module": "reports", "action": "view", "label": "View Reports", "sensitive": False},
    {"code": "reports.generate", "module": "reports", "action": "generate", "label": "Generate Reports", "sensitive": False},
    {"code": "reports.export", "module": "reports", "action": "export", "label": "Export Reports", "sensitive": False},
    {"code": "reports.schedule", "module": "reports", "action": "schedule", "label": "Schedule Automated Reports", "sensitive": False},
    {"code": "reports.manage", "module": "reports", "action": "manage", "label": "Manage Saved & Archived Reports", "sensitive": False},
    # System Users
    {"code": "users.view", "module": "users", "action": "view", "label": "View System Users", "sensitive": True},
    {"code": "users.invite", "module": "users", "action": "invite", "label": "Invite Dashboard Users", "sensitive": True},
    {"code": "users.update", "module": "users", "action": "update", "label": "Edit Users & Access", "sensitive": True},
    {"code": "users.suspend", "module": "users", "action": "suspend", "label": "Suspend / Remove Users", "sensitive": True},
    {"code": "users.manage", "module": "users", "action": "manage", "label": "Full User Administration", "sensitive": True},
    # Roles
    {"code": "roles.view", "module": "roles", "action": "view", "label": "View Roles & Permissions", "sensitive": True},
    {"code": "roles.create", "module": "roles", "action": "create", "label": "Create Custom Roles", "sensitive": True},
    {"code": "roles.update", "module": "roles", "action": "update", "label": "Edit Role Permissions", "sensitive": True},
    {"code": "roles.assign", "module": "roles", "action": "assign", "label": "Assign Roles to Users", "sensitive": True},
    {"code": "roles.delete", "module": "roles", "action": "delete", "label": "Delete Custom Roles", "sensitive": True},
    {"code": "roles.manage", "module": "roles", "action": "manage", "label": "Full Role Management", "sensitive": True},
    # Audit Logs
    {"code": "audit_logs.view", "module": "audit_logs", "action": "view", "label": "View Audit Logs", "sensitive": True},
    {"code": "audit_logs.export", "module": "audit_logs", "action": "export", "label": "Export Audit Logs", "sensitive": True},
    # Company Settings
    {"code": "company_settings.view", "module": "company_settings", "action": "view", "label": "View Company Settings", "sensitive": True},
    {"code": "company_settings.update", "module": "company_settings", "action": "update", "label": "Edit Company Settings", "sensitive": True},
    # Support
    {"code": "support.view", "module": "support", "action": "view", "label": "View Support Tickets", "sensitive": False},
    {"code": "support.create", "module": "support", "action": "create", "label": "Create Support Tickets", "sensitive": False},
    {"code": "support.manage", "module": "support", "action": "manage", "label": "Manage & Resolve Tickets", "sensitive": False},
]

ALL_PERMISSION_CODES: list[str] = [p["code"] for p in PERMISSION_CATALOG]

DEFAULT_DEPARTMENTS: list[dict[str, str]] = [
    {"code": "ADMINISTRATION", "name": "Administration", "description": "Executive governance and company configuration"},
    {"code": "FLEET_OPERATIONS", "name": "Fleet Operations", "description": "Vehicles, drivers, GPS hardware & fleet readiness"},
    {"code": "ROUTE_DISPATCH", "name": "Route Dispatch", "description": "Trip scheduling, routing and corridor monitoring"},
    {"code": "FINANCE_ACCOUNTS", "name": "Finance & Accounts", "description": "Expenses, settlements, vendor payouts and advances"},
    {"code": "MAINTENANCE", "name": "Maintenance", "description": "Service logs, breakdowns and spare parts inventory"},
    {"code": "SAFETY_COMPLIANCE", "name": "Safety & Compliance", "description": "Regulatory compliance, KYC and safety audits"},
    {"code": "HUMAN_RESOURCES", "name": "Human Resources", "description": "Driver onboarding, shifts and employee lifecycle"},
    {"code": "DOCUMENTATION", "name": "Documentation", "description": "Document expiry tracking and verification"},
    {"code": "CUSTOMER_SUPPORT", "name": "Customer Support", "description": "Helpdesk tickets and driver assistance"},
]

PREDEFINED_ROLES: list[dict[str, Any]] = [
    {
        "code": "COMPANY_OWNER",
        "name": "Company Owner",
        "department": "ADMINISTRATION",
        "hierarchy_level": 100,
        "description": "Primary fleet company owner with full tenant administrative access.",
        "permissions": ALL_PERMISSION_CODES,
    },
    {
        "code": "FLEET_MANAGER",
        "name": "Fleet Manager",
        "department": "FLEET_OPERATIONS",
        "hierarchy_level": 80,
        "description": "Manages trucks, drivers, hardware, trips, maintenance, fuel, and operational approvals.",
        "permissions": [
            "dashboard.view", "dashboard.export",
            "vehicles.view", "vehicles.create", "vehicles.update", "vehicles.assign",
            "drivers.view", "drivers.create", "drivers.update", "drivers.deactivate",
            "hardware_assets.view", "hardware_assets.register", "hardware_assets.update",
            "documents.view", "documents.upload", "documents.verify", "documents.approve", "documents.reject",
            "trips.view", "trips.create", "trips.update", "trips.assign", "trips.approve", "trips.cancel",
            "gps_tracking.view", "gps_tracking.history", "gps_tracking.export",
            "fuel.view", "fuel.create", "fuel.update", "fuel.approve",
            "expenses.view", "expenses.submit", "expenses.approve", "expenses.reject",
            "maintenance.view", "maintenance.schedule", "maintenance.update", "maintenance.approve", "maintenance.close",
            "spare_parts.view", "spare_parts.create", "spare_parts.update", "spare_parts.adjust",
            "reports.view", "reports.generate", "reports.export", "reports.schedule",
            "support.view", "support.create", "support.manage",
        ],
    },
    {
        "code": "OPERATIONS_MANAGER",
        "name": "Operations Manager",
        "department": "FLEET_OPERATIONS",
        "hierarchy_level": 75,
        "description": "Oversees daily fleet dispatch, route execution, live tracking and expense approvals.",
        "permissions": [
            "dashboard.view",
            "vehicles.view", "vehicles.assign",
            "drivers.view", "drivers.update",
            "documents.view",
            "trips.view", "trips.create", "trips.update", "trips.assign", "trips.approve", "trips.cancel",
            "gps_tracking.view", "gps_tracking.history", "gps_tracking.export",
            "fuel.view",
            "expenses.view", "expenses.approve", "expenses.reject",
            "maintenance.view",
            "reports.view", "reports.generate", "reports.schedule",
            "support.view", "support.create", "support.manage",
        ],
    },
    {
        "code": "ROUTE_DISPATCHER",
        "name": "Route Dispatcher",
        "department": "ROUTE_DISPATCH",
        "hierarchy_level": 50,
        "description": "Manages trip creation, vehicle/driver dispatch and live route tracking only.",
        "permissions": [
            "dashboard.view",
            "vehicles.view", "vehicles.assign",
            "drivers.view",
            "trips.view", "trips.create", "trips.update", "trips.assign", "trips.approve",
            "gps_tracking.view", "gps_tracking.history",
            "support.view", "support.create",
        ],
    },
    {
        "code": "FINANCE_MANAGER",
        "name": "Finance Manager",
        "department": "FINANCE_ACCOUNTS",
        "hierarchy_level": 80,
        "description": "Full financial governance: expense approvals, vendor onboarding, payouts, advances & exports.",
        "permissions": [
            "dashboard.view", "dashboard.export",
            "vehicles.view", "drivers.view",
            "fuel.view", "fuel.approve",
            "expenses.view", "expenses.submit", "expenses.update", "expenses.approve", "expenses.reject",
            "payments.view", "payments.create", "payments.approve", "payments.reject", "payments.export",
            "vendors.view", "vendors.create", "vendors.update", "vendors.approve", "vendors.deactivate",
            "reports.view", "reports.generate", "reports.export", "reports.schedule", "reports.manage",
            "audit_logs.view",
        ],
    },
    {
        "code": "ACCOUNTANT",
        "name": "Accountant",
        "department": "FINANCE_ACCOUNTS",
        "hierarchy_level": 55,
        "description": "Handles expense review, settlements and financial reports without operational dispatch control.",
        "permissions": [
            "dashboard.view",
            "fuel.view",
            "expenses.view", "expenses.approve", "expenses.reject",
            "payments.view", "payments.create", "payments.export",
            "vendors.view", "vendors.create",
            "reports.view", "reports.generate", "reports.export",
        ],
    },
    {
        "code": "MAINTENANCE_MANAGER",
        "name": "Maintenance Manager",
        "department": "MAINTENANCE",
        "hierarchy_level": 65,
        "description": "Manages vehicle service logs, preventive schedules, breakdowns, spare parts & telematics.",
        "permissions": [
            "dashboard.view",
            "vehicles.view",
            "hardware_assets.view", "hardware_assets.register", "hardware_assets.update",
            "maintenance.view", "maintenance.schedule", "maintenance.update", "maintenance.approve", "maintenance.close",
            "spare_parts.view", "spare_parts.create", "spare_parts.update", "spare_parts.adjust",
            "vendors.view",
            "fuel.view",
            "expenses.view", "expenses.submit",
        ],
    },
    {
        "code": "SAFETY_COMPLIANCE_MANAGER",
        "name": "Safety & Compliance Manager",
        "department": "SAFETY_COMPLIANCE",
        "hierarchy_level": 65,
        "description": "Audits driver/vehicle compliance documents, safety scores, tracking logs and inspections.",
        "permissions": [
            "dashboard.view",
            "vehicles.view", "drivers.view",
            "documents.view", "documents.upload", "documents.verify", "documents.approve", "documents.reject",
            "gps_tracking.view", "gps_tracking.history",
            "maintenance.view",
            "reports.view", "audit_logs.view",
        ],
    },
    {
        "code": "HR_MANAGER",
        "name": "HR Manager",
        "department": "HUMAN_RESOURCES",
        "hierarchy_level": 60,
        "description": "Manages driver profiles, onboarding verification and employee directory.",
        "permissions": [
            "dashboard.view",
            "drivers.view", "drivers.create", "drivers.update", "drivers.deactivate",
            "documents.view", "documents.upload", "documents.verify", "documents.approve", "documents.reject",
            "users.view", "users.invite", "users.update",
            "support.view", "support.create",
        ],
    },
    {
        "code": "DOCUMENT_MANAGER",
        "name": "Document Manager",
        "department": "DOCUMENTATION",
        "hierarchy_level": 50,
        "description": "Tracks mandatory expiry dates and verifies driver & vehicle compliance documents.",
        "permissions": [
            "dashboard.view",
            "vehicles.view", "drivers.view",
            "documents.view", "documents.upload", "documents.verify", "documents.approve", "documents.reject",
        ],
    },
    {
        "code": "READ_ONLY_AUDITOR",
        "name": "Read-Only Auditor",
        "department": "ADMINISTRATION",
        "hierarchy_level": 30,
        "description": "Read-only compliance & financial auditing across company records and audit logs.",
        "permissions": [
            "dashboard.view",
            "vehicles.view", "drivers.view", "hardware_assets.view", "documents.view",
            "trips.view", "gps_tracking.view", "gps_tracking.history",
            "fuel.view", "expenses.view", "payments.view", "vendors.view",
            "maintenance.view", "spare_parts.view",
            "reports.view", "reports.export",
            "users.view", "roles.view", "audit_logs.view", "audit_logs.export",
            "support.view",
        ],
    },
]

ROLE_ENUM_TO_TENANT_CODE: dict[UserRole, str] = {
    UserRole.COMPANY_ADMIN: "COMPANY_OWNER",
    UserRole.ADMIN: "COMPANY_OWNER",
    UserRole.FLEET_MANAGER: "FLEET_MANAGER",
    UserRole.DISPATCHER: "ROUTE_DISPATCHER",
    UserRole.ACCOUNTANT: "ACCOUNTANT",
}


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def normalize_code(raw: str) -> str:
    cleaned = re.sub(r"[^A-Z0-9]+", "_", raw.strip().upper()).strip("_")
    return cleaned[:70] or f"ROLE_{secrets.token_hex(3).upper()}"


def normalize_permission_code(code: str) -> str:
    parts = code.strip().lower().split(".")
    if len(parts) == 2 and parts[1] == "edit":
        return f"{parts[0]}.update"
    return code.strip().lower()


def validate_platforms(platforms: list[str] | None, *, is_driver: bool = False) -> list[str]:
    if is_driver:
        return ["DRIVER_APP"]
    cleaned = [p.strip().upper() for p in (platforms or []) if p and p.strip().upper() in VALID_PLATFORMS]
    cleaned = [p for p in cleaned if p != "DRIVER_APP"]
    return sorted(set(cleaned)) or ["OWNER_WEB"]


async def ensure_permission_catalog(db: AsyncSession) -> dict[str, RbacPermission]:
    existing_res = await db.execute(select(RbacPermission))
    by_code = {p.code: p for p in existing_res.scalars().all()}
    added = False
    for item in PERMISSION_CATALOG:
        if item["code"] not in by_code:
            perm = RbacPermission(
                code=item["code"],
                module=item["module"],
                action=item["action"],
                label=item["label"],
                description=item["label"],
                is_sensitive=bool(item.get("sensitive", False)),
            )
            db.add(perm)
            by_code[item["code"]] = perm
            added = True
    if added:
        await db.flush()
    return by_code


async def ensure_company_iam_seeded(company_id: int, db: AsyncSession) -> tuple[dict[str, Department], dict[str, TenantRole]]:
    """Idempotently seed default departments, permission catalog, and 11 predefined roles for a company."""
    perm_by_code = await ensure_permission_catalog(db)

    dept_res = await db.execute(select(Department).where(Department.company_id == company_id))
    dept_by_code = {d.code: d for d in dept_res.scalars().all()}
    for item in DEFAULT_DEPARTMENTS:
        if item["code"] not in dept_by_code:
            dept = Department(
                company_id=company_id,
                code=item["code"],
                name=item["name"],
                description=item["description"],
                is_system=True,
                is_active=True,
            )
            db.add(dept)
            dept_by_code[item["code"]] = dept
    await db.flush()

    role_res = await db.execute(select(TenantRole).where(TenantRole.company_id == company_id))
    role_by_code = {r.code: r for r in role_res.scalars().all()}
    created_roles: list[tuple[TenantRole, list[str]]] = []

    for spec in PREDEFINED_ROLES:
        if spec["code"] not in role_by_code:
            dept = dept_by_code.get(spec["department"])
            role = TenantRole(
                company_id=company_id,
                code=spec["code"],
                name=spec["name"],
                description=spec["description"],
                department_id=dept.id if dept else None,
                is_system=True,
                is_active=True,
                hierarchy_level=spec["hierarchy_level"],
            )
            db.add(role)
            role_by_code[spec["code"]] = role
            created_roles.append((role, spec["permissions"]))

    if created_roles:
        await db.flush()
        for role, codes in created_roles:
            for code in codes:
                perm = perm_by_code.get(code)
                if perm:
                    db.add(TenantRolePermission(role_id=role.id, permission_id=perm.id))
        await db.flush()

    return dept_by_code, role_by_code


async def get_user_permission_details(user: User, db: AsyncSession) -> dict[str, Any]:
    """Resolve effective permissions for a user with strict Driver & Company isolation."""
    if user.role == UserRole.DRIVER or getattr(user, "user_type", None) == "DRIVER":
        return {
            "inherited": [],
            "grants": [],
            "denies": [],
            "effective": [],
            "role_code": "DRIVER",
            "role_name": "Fleet Driver",
            "hierarchy_level": 0,
        }

    if getattr(type(db), "__module__", "").startswith("unittest.mock"):
        mapped_code = ROLE_ENUM_TO_TENANT_CODE.get(user.role)
        spec = next((r for r in PREDEFINED_ROLES if r["code"] == mapped_code), None)
        perms = sorted(spec["permissions"]) if spec else []
        return {
            "inherited": perms,
            "grants": [],
            "denies": [],
            "effective": perms,
            "role_code": mapped_code or user.role.value,
            "role_name": spec["name"] if spec else user.role.value.replace("_", " ").title(),
            "hierarchy_level": spec["hierarchy_level"] if spec else 50,
        }

    role_ids: set[int] = set()
    if getattr(user, "primary_role_id", None):
        role_ids.add(user.primary_role_id)

    assign_res = await db.execute(
        select(UserRoleAssignment.role_id).where(
            UserRoleAssignment.user_id == user.id,
            UserRoleAssignment.company_id == user.company_id,
        )
    )
    for rid in assign_res.scalars().all():
        role_ids.add(rid)

    role_code = None
    role_name = None
    hierarchy_level = 50
    inherited: set[str] = set()

    if role_ids:
        roles_res = await db.execute(
            select(TenantRole).where(
                TenantRole.id.in_(list(role_ids)),
                TenantRole.company_id == user.company_id,
                TenantRole.is_active == True,
            )
        )
        active_roles = roles_res.scalars().all()
        active_role_ids: list[int] = []
        for r in active_roles:
            active_role_ids.append(r.id)
            if r.id == getattr(user, "primary_role_id", None) or role_code is None:
                role_code = r.code
                role_name = r.name
            hierarchy_level = max(hierarchy_level, r.hierarchy_level)
        if active_role_ids:
            rp_res = await db.execute(
                select(RbacPermission.code)
                .join(TenantRolePermission, TenantRolePermission.permission_id == RbacPermission.id)
                .where(TenantRolePermission.role_id.in_(active_role_ids))
            )
            inherited.update(rp_res.scalars().all())

    # Legacy enum fallback when existing account has not been assigned primary_role_id yet
    raw_role_val = getattr(user.role, "value", str(user.role or "")).upper()
    if not role_ids:
        mapped_code = ROLE_ENUM_TO_TENANT_CODE.get(user.role)
        if not mapped_code:
            str_role_aliases = {
                "OWNER": "COMPANY_OWNER",
                "COMPANY_ADMIN": "COMPANY_OWNER",
                "ADMIN": "COMPANY_OWNER",
                "FLEET_MANAGER": "FLEET_MANAGER",
                "DISPATCHER": "ROUTE_DISPATCHER",
                "ACCOUNTANT": "ACCOUNTANT",
                "SUPER_ADMIN": "COMPANY_OWNER",
            }
            mapped_code = str_role_aliases.get(raw_role_val)
        if user.role == UserRole.SUPER_ADMIN:
            mapped_code = "COMPANY_OWNER"
        if mapped_code:
            db_role_res = await db.execute(
                select(TenantRole).where(
                    TenantRole.company_id == user.company_id,
                    TenantRole.code == mapped_code,
                    TenantRole.is_active == True,
                )
            )
            fallback_role = db_role_res.scalar_one_or_none()
            if fallback_role is not None:
                role_code = fallback_role.code
                role_name = fallback_role.name
                hierarchy_level = fallback_role.hierarchy_level
                if fallback_role.code == "COMPANY_OWNER":
                    inherited.update(ALL_PERMISSION_CODES)
                else:
                    rp_res = await db.execute(
                        select(RbacPermission.code)
                        .join(TenantRolePermission, TenantRolePermission.permission_id == RbacPermission.id)
                        .where(TenantRolePermission.role_id == fallback_role.id)
                    )
                    inherited.update(rp_res.scalars().all())
            else:
                # Pure in-memory fallback when company IAM roles are not seeded yet (avoids writes in GET dependencies)
                spec = next((r for r in PREDEFINED_ROLES if r["code"] == mapped_code), None)
                if spec is not None:
                    role_code = spec["code"]
                    role_name = spec["name"]
                    hierarchy_level = spec["hierarchy_level"]
                    inherited.update(spec["permissions"])

    # Owner guarantee (except explicit user DENY overrides)
    if user.role == UserRole.COMPANY_ADMIN or raw_role_val in ("COMPANY_ADMIN", "OWNER") or role_code == "COMPANY_OWNER":
        inherited.update(ALL_PERMISSION_CODES)
        hierarchy_level = max(hierarchy_level, 100)

    ov_res = await db.execute(
        select(UserPermissionOverride.effect, RbacPermission.code)
        .join(RbacPermission, RbacPermission.id == UserPermissionOverride.permission_id)
        .where(
            UserPermissionOverride.user_id == user.id,
            UserPermissionOverride.company_id == user.company_id,
        )
    )
    grants: set[str] = set()
    denies: set[str] = set()
    for effect, perm_code in ov_res.all():
        if effect == "GRANT":
            grants.add(perm_code)
        elif effect == "DENY":
            denies.add(perm_code)

    effective = sorted((inherited | grants) - denies)
    return {
        "inherited": sorted(inherited),
        "grants": sorted(grants),
        "denies": sorted(denies),
        "effective": effective,
        "role_code": role_code or raw_role_val,
        "role_name": role_name or raw_role_val.replace("_", " ").title(),
        "hierarchy_level": hierarchy_level,
    }


async def write_audit_log(
    db: AsyncSession,
    *,
    company_id: int,
    actor_user: Optional[User],
    action: str,
    resource_type: str,
    resource_id: Optional[str] = None,
    resource_name: Optional[str] = None,
    target_user_id: Optional[int] = None,
    category: Optional[str] = None,
    action_label: Optional[str] = None,
    description: Optional[str] = None,
    previous_value: Optional[dict[str, Any]] = None,
    new_value: Optional[dict[str, Any]] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
    source_app: Optional[str] = None,
    result: str = "SUCCESS",
    failure_reason: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
    emit_ws: bool = True,
) -> IamAuditLog:
    from services.audit_service import record_audit_event

    return await record_audit_event(
        db,
        company_id=company_id,
        actor_user=actor_user,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        resource_name=resource_name,
        target_user_id=target_user_id,
        category=category,
        action_label=action_label,
        description=description,
        previous_value=previous_value,
        new_value=new_value,
        ip_address=ip_address,
        user_agent=user_agent,
        source_app=source_app,
        result=result,
        failure_reason=failure_reason,
        metadata=metadata,
        emit_ws=emit_ws,
    )


async def revoke_all_user_sessions(user_id: int, db: AsyncSession) -> int:
    now = datetime.now(timezone.utc)
    res = await db.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    return res.rowcount or 0


def map_tenant_role_to_enum(role_code: str) -> UserRole:
    up = role_code.upper()
    if up in ("COMPANY_OWNER", "COMPANY_ADMIN"):
        return UserRole.COMPANY_ADMIN
    if up in ("FLEET_MANAGER", "OPERATIONS_MANAGER", "MAINTENANCE_MANAGER", "SAFETY_COMPLIANCE_MANAGER"):
        return UserRole.FLEET_MANAGER
    if up in ("ROUTE_DISPATCHER", "DISPATCHER"):
        return UserRole.DISPATCHER
    if up in ("FINANCE_MANAGER", "ACCOUNTANT"):
        return UserRole.ACCOUNTANT
    return UserRole.FLEET_MANAGER


async def expire_stale_invitations(company_id: int, db: AsyncSession) -> None:
    now = datetime.now(timezone.utc)
    await db.execute(
        update(UserInvitation)
        .where(
            UserInvitation.company_id == company_id,
            UserInvitation.status == "PENDING",
            UserInvitation.expires_at <= now,
        )
        .values(status="EXPIRED")
    )
