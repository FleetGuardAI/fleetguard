import uuid
import random
import pytest
from fastapi.testclient import TestClient
from main import app

def test_user_cannot_read_other_company_event_and_evidence():
    with TestClient(app) as client:
        # Setup: Register two companies
        id_a = str(uuid.uuid4())[:8]
        id_b = str(uuid.uuid4())[:8]
        
        comp_a = client.post("/api/v1/auth/register", json={
            "company_name": f"Company A {id_a}",
            "owner_name": f"Owner A {id_a}",
            "mobile_number": f"99{random.randint(10000000, 99999999)}",
            "email": f"ownera_{id_a}@iso.com",
            "password": "password123",
            "confirm_password": "password123"
        })
        
        comp_b = client.post("/api/v1/auth/register", json={
            "company_name": f"Company B {id_b}",
            "owner_name": f"Owner B {id_b}",
            "mobile_number": f"99{random.randint(10000000, 99999999)}",
            "email": f"ownerb_{id_b}@iso.com",
            "password": "password123",
            "confirm_password": "password123"
        })
        
        assert comp_a.status_code in [200, 201]
        assert comp_b.status_code in [200, 201]
        
        token_a = comp_a.json()["token"]["access_token"]
        token_b = comp_b.json()["token"]["access_token"]
        
        headers_a = {"Authorization": f"Bearer {token_a}"}
        headers_b = {"Authorization": f"Bearer {token_b}"}
        
        # TEST 1: Read Event
        event_payload = {
            "event_type": "FUEL_FILLED",
            "entity_type": "VEHICLE",
            "entity_id": f"MH{random.randint(10,99)}AB{random.randint(1000,9999)}",
            "occurred_at": "2026-08-30T10:00:00Z",
            "capture_method": "MANUAL_ENTRY",
            "payload": {"liters": 45}
        }
        
        res_evt_a = client.post("/api/v1/events", headers=headers_a, json=event_payload)
        assert res_evt_a.status_code in [200, 201], f"Failed to create event: {res_evt_a.text}"
        event_a_id = res_evt_a.json()["id"]
        
        # Company B tries to read Company A's event
        res_get_evt_b = client.get(f"/api/v1/events/{event_a_id}", headers=headers_b)
        assert res_get_evt_b.status_code == 404, "Isolation failed: Company B could read Company A's event"

        # TEST 2: Evidence URL
        event_payload_2 = {
            "event_type": "FUEL_FILLED",
            "entity_type": "VEHICLE",
            "entity_id": f"MH{random.randint(10,99)}AB{random.randint(1000,9999)}",
            "occurred_at": "2026-08-30T10:00:00Z",
            "capture_method": "MANUAL_ENTRY",
            "payload": {"storage_path": "uploads/company_a/receipt.jpg"}
        }
        
        res_evt_a_2 = client.post("/api/v1/events", headers=headers_a, json=event_payload_2)
        event_a_id_2 = res_evt_a_2.json()["id"]
        
        evidence_payload = {
            "evidence_type": "RECEIPT_DOCUMENT",
            "source": "WHATSAPP",
            "status": "COMPLETED",
            "summary": "Receipt for fuel",
            "raw_data": {"path": "uploads/company_a/receipt.jpg"}
        }
        
        res_evd_a = client.post(f"/api/v1/events/{event_a_id_2}/evidence", headers=headers_a, json=evidence_payload)
        assert res_evd_a.status_code in [200, 201], f"Failed to create evidence: {res_evd_a.text}"
        evidence_a_id = res_evd_a.json()["id"]
        
        res_url_b = client.get(f"/api/v1/events/{event_a_id_2}/evidence/{evidence_a_id}/url", headers=headers_b)
        assert res_url_b.status_code == 404, "Isolation failed: Company B could get signed URL for Company A's evidence"


@pytest.mark.asyncio
async def test_event_and_evidence_read_rbac_and_tenant_isolation(db_session):
    from datetime import datetime, timedelta, timezone
    from httpx import ASGITransport, AsyncClient
    from database import get_db, get_uow
    from infrastructure.uow import AbstractUnitOfWork, RepositoryRegistry
    from models.auth_session import AuthSession
    from models.company import Company, CompanyStatus
    from models.evidence import Evidence, EvidenceStatus, EvidenceType
    from models.operational_event import CaptureMethod, EntityType, EventType, OperationalEvent
    from models.user import User, UserRole
    from services.auth_service import _create_access_token
    from utils.security import hash_password

    uid = uuid.uuid4().hex[:8]
    comp_a = Company(
        company_name=f"RBAC Fleet A {uid}",
        owner_name="Owner A",
        mobile_number=f"+9191{uid[:8]}",
        email=f"rbac_a_{uid}@test.local",
        status=CompanyStatus.ACTIVE,
    )
    comp_b = Company(
        company_name=f"RBAC Fleet B {uid}",
        owner_name="Owner B",
        mobile_number=f"+9192{uid[:8]}",
        email=f"rbac_b_{uid}@test.local",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add_all([comp_a, comp_b])
    await db_session.flush()

    driver_a = User(
        company_id=comp_a.id,
        full_name="Driver A",
        email=f"drv_evt_{uid}@test.local",
        mobile_number=f"+9193{uid[:8]}",
        password_hash=hash_password("Pass#1234"),
        role=UserRole.DRIVER,
        is_active=True,
    )
    manager_a = User(
        company_id=comp_a.id,
        full_name="Fleet Manager A",
        email=f"mgr_evt_{uid}@test.local",
        mobile_number=f"+9194{uid[:8]}",
        password_hash=hash_password("Pass#1234"),
        role=UserRole.FLEET_MANAGER,
        is_active=True,
    )
    manager_b = User(
        company_id=comp_b.id,
        full_name="Fleet Manager B",
        email=f"mgr_b_evt_{uid}@test.local",
        mobile_number=f"+9195{uid[:8]}",
        password_hash=hash_password("Pass#1234"),
        role=UserRole.FLEET_MANAGER,
        is_active=True,
    )
    db_session.add_all([driver_a, manager_a, manager_b])
    await db_session.flush()

    event_a = OperationalEvent(
        company_id=comp_a.id,
        event_type=EventType.FUEL_FILLED,
        entity_type=EntityType.VEHICLE,
        entity_id="MH12RBAC01",
        occurred_at=datetime.now(timezone.utc),
        capture_method=CaptureMethod.MANUAL_ENTRY,
        payload={"liters": 50, "storage_path": f"company_{comp_a.id}/receipt.jpg"},
    )
    db_session.add(event_a)
    await db_session.flush()

    evidence_a = Evidence(
        event_id=event_a.id,
        evidence_type=EvidenceType.RECEIPT_DOCUMENT,
        source="MANUAL_ENTRY",
        status=EvidenceStatus.COMPLETED,
        summary="Fuel receipt",
        raw_data={"path": f"company_{comp_a.id}/receipt.jpg"},
    )
    db_session.add(evidence_a)
    await db_session.flush()

    async def _make_headers(user: User) -> dict[str, str]:
        jti = f"jti-{uuid.uuid4().hex}"
        db_session.add(
            AuthSession(
                user_id=user.id,
                company_id=user.company_id,
                session_jti=jti,
                remember_me=False,
                expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            )
        )
        await db_session.flush()
        token = _create_access_token(user, jti=jti, remember_me=False)
        return {"Authorization": f"Bearer {token}"}

    drv_headers = await _make_headers(driver_a)
    mgr_a_headers = await _make_headers(manager_a)
    mgr_b_headers = await _make_headers(manager_b)
    await db_session.commit()

    class _TestUoW(AbstractUnitOfWork):
        def __init__(self, session):
            self._session = session
            self.session = session
            self.repositories = RepositoryRegistry(session)

        async def commit(self):
            await self._session.commit()

        async def rollback(self):
            await self._session.rollback()

    async def override_get_db():
        yield db_session

    async def override_get_uow():
        yield _TestUoW(db_session)

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_uow] = override_get_uow
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. DRIVER receives 403 Forbidden on event and evidence read endpoints
            r_drv_evt = await client.get(f"/api/v1/events/{event_a.id}", headers=drv_headers)
            assert r_drv_evt.status_code == 403

            r_drv_evd = await client.get(f"/api/v1/events/{event_a.id}/evidence", headers=drv_headers)
            assert r_drv_evd.status_code == 403

            r_drv_url = await client.get(
                f"/api/v1/events/{event_a.id}/evidence/{evidence_a.id}/url",
                headers=drv_headers,
            )
            assert r_drv_url.status_code == 403

            # 2. FLEET_MANAGER receives 200 OK for own company event & evidence
            r_mgr_evt = await client.get(f"/api/v1/events/{event_a.id}", headers=mgr_a_headers)
            assert r_mgr_evt.status_code == 200
            assert r_mgr_evt.json()["id"] == str(event_a.id)
            assert r_mgr_evt.json()["company_id"] == comp_a.id

            r_mgr_evd = await client.get(f"/api/v1/events/{event_a.id}/evidence", headers=mgr_a_headers)
            assert r_mgr_evd.status_code == 200
            assert len(r_mgr_evd.json()) == 1
            assert r_mgr_evd.json()[0]["id"] == str(evidence_a.id)

            r_mgr_url = await client.get(
                f"/api/v1/events/{event_a.id}/evidence/{evidence_a.id}/url",
                headers=mgr_a_headers,
            )
            assert r_mgr_url.status_code == 200
            assert "signed_url" in r_mgr_url.json()

            # 3. Cross-tenant FLEET_MANAGER receives 404 Not Found
            r_cross_evt = await client.get(f"/api/v1/events/{event_a.id}", headers=mgr_b_headers)
            assert r_cross_evt.status_code == 404

            r_cross_evd = await client.get(f"/api/v1/events/{event_a.id}/evidence", headers=mgr_b_headers)
            assert r_cross_evd.status_code == 404

            r_cross_url = await client.get(
                f"/api/v1/events/{event_a.id}/evidence/{evidence_a.id}/url",
                headers=mgr_b_headers,
            )
            assert r_cross_url.status_code == 404
    finally:
        app.dependency_overrides.clear()
