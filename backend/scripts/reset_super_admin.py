import asyncio
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import select

from database import async_session_factory
from models.admin_domain import AdminRoleType, AdminUser
from services.admin_auth_service import get_password_hash
from services.admin_rbac import ensure_admin_roles_and_permissions_seeded


async def reset_admin():
    admin_email = (os.environ.get("ADMIN_EMAIL") or "").strip().lower()
    admin_password = os.environ.get("ADMIN_PASSWORD") or ""
    if not admin_email or not admin_password:
        print("ERROR: ADMIN_EMAIL and ADMIN_PASSWORD environment variables are required.")
        sys.exit(1)

    async with async_session_factory() as db:
        roles = await ensure_admin_roles_and_permissions_seeded(db)
        super_admin_role = roles[AdminRoleType.SUPER_ADMIN.value]

        existing = (
            await db.execute(select(AdminUser).where(AdminUser.email == admin_email))
        ).scalar_one_or_none()
        if existing:
            existing.password_hash = get_password_hash(admin_password)
            existing.role_id = super_admin_role.id
            existing.is_active = True
            existing.account_status = "ACTIVE"
        else:
            db.add(
                AdminUser(
                    full_name="System Super Admin",
                    email=admin_email,
                    password_hash=get_password_hash(admin_password),
                    role_id=super_admin_role.id,
                    is_active=True,
                    account_status="ACTIVE",
                )
            )
        await db.commit()
        print(f"Super Admin reset/created: {admin_email}")


if __name__ == "__main__":
    asyncio.run(reset_admin())
