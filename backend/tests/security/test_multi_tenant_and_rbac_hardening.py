"""
Multi-tenancy, RBAC, and DB-backed revocation regression tests.
Covers critical & high security remediations from docs/SECURITY_AUDIT.md.
"""

import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from database import get_db, get_uow
from infrastructure.uow import AbstractUnitOfWork, RepositoryRegistry
from main import app
from models.admin_domain import AdminRole, AdminRoleType, AdminUser, RevokedAdminToken
from models.asset_domain import Asset, AssetOperationalStatus
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.document import Document, DocumentStorageStatus, DocumentVerificationStatus
from models.driver_domain import Driver, DriverStatus
from models.evidence import Evidence, EvidenceStatus, EvidenceType
from models.fleet_invite import FleetInvite
from models.maintenance_domain import MaintenanceCategory, MaintenanceRecord, MaintenanceStatus
from models.operational_event import CaptureMethod, EntityType, EventType, OperationalEvent
from models.user import User, UserRole
from models.vehicle_domain import Vehicle, VehicleStatus
from services.admin_auth_service import (
    ALGORITHM as ADMIN_ALGORITHM,
    clear_admin_revocations_for_testing,
    create_access_token as create_admin_token,
    get_admin_jwt_secret,
    get_current_admin,
    is_admin_token_revoked_db,
    revoke_all_admin_tokens_for_user_db,
)
from services.auth_service import _create_access_token, get_current_user
from services.file_upload_service import storage_service
from utils.security import hash_password


class _TestUoW(AbstractUnitOfWork):
    def __init__(self, session):
        self._session = session
        self.session = session
        self.repositories = RepositoryRegistry(session)

    async def commit(self):
        await self._session.commit()

    async def rollback(self):
        await self._session.rollback()


async def _seed_user_with_token(
    db_session,
    *,
    company_id: int | None,
    role: UserRole,
    prefix: str,
) -> tuple[User, dict[str, str]]:
    uid = uuid.uuid4().hex[:8]
    user = User(
        company_id=company_id,
        full_name=f"{prefix} {uid}",
        email=f"{prefix}_{uid}@vahan-sec.test",
        mobile_number=f"+919{uuid.uuid4().int % 10**9:09d}",
        password_hash=hash_password("SecTestPass#123"),
        role=role,
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()

    jti = uuid.uuid4().hex
    if company_id:
        session = AuthSession(
            user_id=user.id,
            company_id=company_id,
            session_jti=jti,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=2),
        )
        db_session.add(session)
        await db_session.flush()

    token = _create_access_token(user, jti, False)
    return user, {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_db_backed_admin_revocation_survives_memory_clear(db_session):
    """SEC-02: Admin logout and bulk revocation persist in PostgreSQL across worker restarts."""
    clear_admin_revocations_for_testing()
    uid = uuid.uuid4().hex[:6]

    res = await db_session.execute(select(AdminRole).where(AdminRole.name == AdminRoleType.SUPER_ADMIN))
    role = res.scalar_one_or_none()
    if not role:
        role = AdminRole(name=AdminRoleType.SUPER_ADMIN, description="Platform Super Admin")
        db_session.add(role)
        await db_session.flush()

    admin = AdminUser(
        full_name=f"Sec Admin {uid}",
        email=f"db_rev_{uid}@fleetguard.test",
        password_hash=hash_password("SuperSecretAdmin123!"),
        role_id=role.id,
        is_active=True,
    )
    db_session.add(admin)
    await db_session.commit()

    tok1 = create_admin_token({"admin_id": str(admin.id), "role": "SUPER_ADMIN"})
    payload1 = jwt.decode(tok1, get_admin_jwt_secret(), algorithms=[ADMIN_ALGORITHM])

    app.dependency_overrides[get_db] = lambda: db_session
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            logout_res = await client.post(
                "/api/v1/admin/auth/logout",
                headers={"Authorization": f"Bearer {tok1}"},
            )
            assert logout_res.status_code == 200

            # Simulate worker restart / another worker by wiping in-memory sets
            clear_admin_revocations_for_testing()

            revoked_row = (
                await db_session.execute(
                    select(RevokedAdminToken).where(RevokedAdminToken.jti == payload1["jti"])
                )
            ).scalar_one_or_none()
            assert revoked_row is not None
            assert await is_admin_token_revoked_db(payload1["jti"], db=db_session) is True

            me_after = await client.get(
                "/api/v1/admin/auth/me",
                headers={"Authorization": f"Bearer {tok1}"},
            )
            assert me_after.status_code == 401
    finally:
        app.dependency_overrides.pop(get_db, None)
        clear_admin_revocations_for_testing()

    # Test DB-backed bulk user revocation cutoff
    old_tok = create_admin_token(
        {
            "admin_id": str(admin.id),
            "role": "SUPER_ADMIN",
            "iat": int(datetime.now(timezone.utc).timestamp()) - 30,
        }
    )
    await revoke_all_admin_tokens_for_user_db(admin.id, db_session)
    clear_admin_revocations_for_testing()
    with pytest.raises(Exception):
        await get_current_admin(token=old_tok, db=db_session)


@pytest.mark.asyncio
async def test_cross_tenant_and_rbac_endpoint_isolation(db_session):
    """SEC-03/04/05/07: Enforce driver exclusion, cross-tenant FK validation, and RBAC."""
    uid = uuid.uuid4().hex[:6]
    comp_a = Company(
        company_name=f"Sec Fleet A {uid}",
        owner_name="Owner A",
        mobile_number=f"+9191{uuid.uuid4().int % 10**8:08d}",
        status=CompanyStatus.ACTIVE,
    )
    comp_b = Company(
        company_name=f"Sec Fleet B {uid}",
        owner_name="Owner B",
        mobile_number=f"+9192{uuid.uuid4().int % 10**8:08d}",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add_all([comp_a, comp_b])
    await db_session.flush()

    owner_a, owner_a_headers = await _seed_user_with_token(
        db_session, company_id=comp_a.id, role=UserRole.COMPANY_ADMIN, prefix="own_a"
    )
    driver_a_user, driver_a_headers = await _seed_user_with_token(
        db_session, company_id=comp_a.id, role=UserRole.DRIVER, prefix="drv_a"
    )
    dispatcher_a, dispatcher_a_headers = await _seed_user_with_token(
        db_session, company_id=comp_a.id, role=UserRole.DISPATCHER, prefix="disp_a"
    )
    accountant_a, accountant_a_headers = await _seed_user_with_token(
        db_session, company_id=comp_a.id, role=UserRole.ACCOUNTANT, prefix="acct_a"
    )

    driver_b = Driver(
        name="Foreign Driver B",
        phone_number=f"+9193{uuid.uuid4().int % 10**8:08d}",
        company_id=comp_b.id,
        status=DriverStatus.ACTIVE,
    )
    veh_a = Vehicle(
        registration_number=f"MH12A{uuid.uuid4().int % 10000:04d}",
        make="Tata",
        model="Prima",
        company_id=comp_a.id,
        status=VehicleStatus.ACTIVE,
    )
    veh_b = Vehicle(
        registration_number=f"MH14B{uuid.uuid4().int % 10000:04d}",
        make="Ashok",
        model="Captain",
        company_id=comp_b.id,
        status=VehicleStatus.ACTIVE,
    )
    db_session.add_all([driver_b, veh_a, veh_b])
    await db_session.flush()

    asset_a = Asset(
        company_id=comp_a.id,
        business_id=f"AST-{uid}",
        imei=f"8600{uuid.uuid4().int % 10**11:011d}",
        device_name="Teltonika FMB920",
        operational_status=AssetOperationalStatus.OK,
    )
    maint_a = MaintenanceRecord(
        business_id=f"MNT-{uid}",
        company_id=comp_a.id,
        vehicle_id=veh_a.id,
        category=MaintenanceCategory.PREVENTIVE,
        status=MaintenanceStatus.SCHEDULED,
    )
    evt1 = OperationalEvent(
        company_id=comp_a.id,
        entity_type=EntityType.EXPENSE,
        entity_id="EXP-1",
        event_type=EventType.EXPENSE_ADDED,
        capture_method=CaptureMethod.SYSTEM_GENERATED,
        occurred_at=datetime.now(timezone.utc),
        payload={"amount": 100},
    )
    evt2 = OperationalEvent(
        company_id=comp_a.id,
        entity_type=EntityType.EXPENSE,
        entity_id="EXP-2",
        event_type=EventType.EXPENSE_ADDED,
        capture_method=CaptureMethod.SYSTEM_GENERATED,
        occurred_at=datetime.now(timezone.utc),
        payload={"amount": 200},
    )
    db_session.add_all([asset_a, maint_a, evt1, evt2])
    await db_session.flush()

    evd1 = Evidence(
        event_id=evt1.id,
        evidence_type=EvidenceType.RECEIPT_DOCUMENT,
        source="APP_UPLOAD",
        status=EvidenceStatus.PENDING,
        summary="Receipt 1",
    )
    db_session.add(evd1)
    await db_session.commit()

    # Stateless/company-less user token must fail closed with 403 (not default to company_id=1)
    no_co_user = User(
        id=999999,
        company_id=None,
        full_name="No Company User",
        email=f"noco_{uid}@vahan-sec.test",
        mobile_number="+919999999999",
        password_hash=hash_password("SecTestPass#123"),
        role=UserRole.COMPANY_ADMIN,
        is_active=True,
    )

    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_uow] = lambda: _TestUoW(db_session)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Drivers cannot view company-wide live GPS tracking or fleet telemetry
            assert (await client.get("/api/v1/tracking/fleet/live", headers=driver_a_headers)).status_code == 403
            assert (await client.get("/api/v1/tracking/drivers", headers=driver_a_headers)).status_code == 403

            # 2. Accountant lacks gps_tracking.* permission
            assert (await client.get("/api/v1/tracking/fleet/live", headers=accountant_a_headers)).status_code == 403

            # 3. Support tickets reject foreign-tenant driver/vehicle references & drivers
            cross_drv_tkt = await client.post(
                "/api/v1/support/tickets",
                headers=owner_a_headers,
                json={
                    "title": "Cross tenant probe",
                    "description": "Trying to reference company B driver",
                    "category": "TECHNICAL",
                    "driver_id": driver_b.id,
                },
            )
            assert cross_drv_tkt.status_code == 404

            cross_veh_tkt = await client.post(
                "/api/v1/support/tickets",
                headers=owner_a_headers,
                json={
                    "title": "Cross tenant probe",
                    "description": "Trying to reference company B vehicle",
                    "category": "TECHNICAL",
                    "vehicle_id": veh_b.id,
                },
            )
            assert cross_veh_tkt.status_code == 404
            assert (await client.get("/api/v1/support/tickets", headers=driver_a_headers)).status_code == 403

            # 4. Documents router fails closed when company_id is missing (never falls back to company_id=1)
            app.dependency_overrides[get_current_user] = lambda: no_co_user
            try:
                assert (await client.get("/api/v1/documents/permit-entities")).status_code == 403
            finally:
                app.dependency_overrides.pop(get_current_user, None)
            assert (await client.get("/api/v1/documents/permit-entities", headers=driver_a_headers)).status_code == 403

            # 5. Evidence status update checks event_id ownership and blocks drivers
            assert (
                await client.patch(
                    f"/api/v1/events/{evt1.id}/evidence/{evd1.id}/status",
                    headers=driver_a_headers,
                    json={"status": "COMPLETED"},
                )
            ).status_code == 403
            assert (
                await client.patch(
                    f"/api/v1/events/{evt2.id}/evidence/{evd1.id}/status",
                    headers=owner_a_headers,
                    json={"status": "COMPLETED"},
                )
            ).status_code == 404

            # 6. Fuel intelligence, legacy asset detail, maintenance sub-writes, and expense approve RBAC
            now = datetime.now(timezone.utc)
            start = (now - timedelta(days=7)).isoformat()
            end = now.isoformat()
            assert (
                await client.get(
                    "/api/v1/intelligence/fuel/summary",
                    params={"period_start": start, "period_end": end},
                    headers=driver_a_headers,
                )
            ).status_code == 403
            assert (await client.get(f"/api/v1/assets/{asset_a.id}", headers=driver_a_headers)).status_code == 403
            assert (
                await client.post(
                    f"/api/v1/maintenance/{maint_a.id}/tasks",
                    headers=driver_a_headers,
                    json={"task_type": "GENERAL_INSPECTION", "description": "Unauthorized"},
                )
            ).status_code == 403
            assert (
                await client.patch(
                    "/api/v1/owner/dashboard/expenses/999999/approve",
                    headers=dispatcher_a_headers,
                    json={},
                )
            ).status_code == 403
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_fleet_transfer_rekeys_document_storage_prefix(db_session):
    """SEC-08: Transferred driver documents are copied into target company storage prefix."""
    uid = uuid.uuid4().hex[:6]
    comp_old = Company(
        company_name=f"Old Co {uid}",
        owner_name="Old Owner",
        mobile_number=f"+9194{uuid.uuid4().int % 10**8:08d}",
        status=CompanyStatus.ACTIVE,
    )
    comp_new = Company(
        company_name=f"New Co {uid}",
        owner_name="New Owner",
        mobile_number=f"+9195{uuid.uuid4().int % 10**8:08d}",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add_all([comp_old, comp_new])
    await db_session.flush()

    drv_user, drv_headers = await _seed_user_with_token(
        db_session, company_id=comp_old.id, role=UserRole.DRIVER, prefix="xfer_drv"
    )
    driver = Driver(
        user_id=drv_user.id,
        company_id=comp_old.id,
        name=f"Transfer Driver {uid}",
        phone_number=drv_user.mobile_number,
        status=DriverStatus.ACTIVE,
    )
    db_session.add(driver)
    await db_session.flush()

    src_doc = Document(
        company_id=comp_old.id,
        target_id=str(driver.id),
        target_type="DRIVER",
        category="DRIVING_LICENSE",
        original_filename="dl.jpg",
        storage_path=f"company_{comp_old.id}/driver_docs/dl_{uid}.jpg",
        mime_type="image/jpeg",
        status=DocumentStorageStatus.STORED,
        verification_status=DocumentVerificationStatus.APPROVED,
    )
    invite = FleetInvite(
        company_id=comp_new.id,
        invite_token=f"XFER{uid.upper()}",
        max_uses=5,
        use_count=0,
        expires_at=datetime.now(timezone.utc) + timedelta(days=3),
    )
    db_session.add_all([src_doc, invite])
    await db_session.commit()

    app.dependency_overrides[get_db] = lambda: db_session
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res = await client.post(
                "/api/v1/driver-app/fleet-transfer",
                headers=drv_headers,
                json={"target_company_id": comp_new.id, "invite_token": invite.invite_token},
            )
            assert res.status_code in (200, 201), res.text

            transferred_docs = (
                await db_session.execute(
                    select(Document).where(
                        Document.company_id == comp_new.id,
                        Document.target_id == str(driver.id),
                        Document.target_type == "DRIVER",
                    )
                )
            ).scalars().all()
            assert len(transferred_docs) == 1
            new_path = transferred_docs[0].storage_path
            assert new_path.startswith(f"company_{comp_new.id}/")
            signed = storage_service.create_signed_url(new_path, expected_company_id=comp_new.id)
            assert signed is not None
    finally:
        app.dependency_overrides.clear()
