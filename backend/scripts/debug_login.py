import asyncio
import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import async_session_factory
from services.admin_auth_service import authenticate_admin
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException

async def test_login():
    admin_email = os.environ["ADMIN_EMAIL"]
    admin_password = os.environ["ADMIN_PASSWORD"]
    async with async_session_factory() as db:
        try:
            admin = await authenticate_admin(admin_email, admin_password, db)
            print("Login successful! User ID:", admin.id)
            print("Role name:", admin.role.name)
        except HTTPException as e:
            print("HTTP Exception:", e.status_code, e.detail)
            
            # Let's inspect the user directly
            from models.admin_domain import AdminUser
            from sqlalchemy import select
            res = await db.execute(select(AdminUser).where(AdminUser.email == admin_email))
            user = res.scalar_one_or_none()
            if not user:
                print("User not found in DB at all!")
            else:
                print("User exists. Is active:", user.is_active)
                
                from services.admin_auth_service import verify_password
                is_valid = verify_password(admin_password, user.password_hash)
                print("Does password verify against stored hash?", is_valid)
        except Exception as e:
            print("Other error:", e)

if __name__ == "__main__":
    asyncio.run(test_login())
