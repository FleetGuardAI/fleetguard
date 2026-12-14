import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI, WebSocket
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

import database
from database import get_db
from main import app
from models.auth_session import AuthSession
from models.company import Company, CompanyStatus
from models.driver_domain import Driver
from models.user import User, UserRole
from services.auth_service import (
    get_current_user_allow_inactive,
    touch_auth_session_last_seen,
)
from tests.conftest import TestSessionLocal, test_engine
from utils.security import create_access_token, hash_password


def _make_auth_token(user: User, jti: str) -> str:
    return create_access_token(
        {
            "sub": str(user.id),
            "jti": jti,
            "company_id": user.company_id,
            "role": user.role.value,
            "type": "access",
        },
        expires_delta=timedelta(minutes=30),
    )


@pytest.mark.asyncio
async def test_repeated_authenticated_requests_throttle_last_seen_at_updates(
    client: TestClient,
    db_session: AsyncSession,
):
    """
    Repeated authenticated requests within 5 minutes must NOT issue
    `UPDATE auth_sessions SET last_seen_at` on every call.
    """
    uid = uuid.uuid4().hex[:8]
    company = Company(
        company_name=f"Throttle Co {uid}",
        owner_name="Owner",
        mobile_number=f"+9199{uid[:8]}",
        email=f"owner_{uid}@test.com",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(company)
    await db_session.flush()

    user = User(
        company_id=company.id,
        full_name="Driver Throttle",
        email=f"driver_{uid}@test.com",
        mobile_number=f"+9188{uid[:8]}",
        password_hash=hash_password("Password123!"),
        role=UserRole.DRIVER,
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()

    stale_time = datetime.now(timezone.utc) - timedelta(minutes=10)
    jti = f"jti-throttle-{uid}"
    auth_session = AuthSession(
        user_id=user.id,
        company_id=company.id,
        session_jti=jti,
        remember_me=False,
        expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        last_seen_at=stale_time,
    )
    db_session.add(auth_session)
    await db_session.flush()

    token = _make_auth_token(user, jti)
    headers = {"Authorization": f"Bearer {token}"}

    auth_session_updates: list[str] = []

    def _capture_sql(conn, cursor, statement, parameters, context, executemany):
        normalized = " ".join(statement.lower().split())
        if normalized.startswith("update auth_sessions") and "last_seen_at" in normalized:
            auth_session_updates.append(statement)

    event.listen(test_engine.sync_engine, "before_cursor_execute", _capture_sql)
    try:
        # First call: last_seen_at is 10 minutes old (> 5 min), so 1 UPDATE is expected.
        resp1 = client.get("/api/v1/auth/sessions", headers=headers)
        assert resp1.status_code == 200
        assert len(auth_session_updates) == 1

        # Subsequent calls within 5 minutes must NOT issue any UPDATE auth_sessions.
        for _ in range(3):
            resp = client.get("/api/v1/auth/sessions", headers=headers)
            assert resp.status_code == 200

        assert len(auth_session_updates) == 1
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", _capture_sql)


@pytest.mark.asyncio
async def test_get_current_user_allow_inactive_throttles_last_seen_at_updates(
    db_session: AsyncSession,
):
    """Inactive-driver onboarding auth dependency must also throttle last_seen_at writes."""
    uid = uuid.uuid4().hex[:8]
    company = Company(
        company_name=f"Inactive Co {uid}",
        owner_name="Owner",
        mobile_number=f"+9197{uid[:8]}",
        email=f"inactive_owner_{uid}@test.com",
        status=CompanyStatus.ACTIVE,
    )
    db_session.add(company)
    await db_session.flush()

    driver_user = User(
        company_id=company.id,
        full_name="Inactive Driver",
        email=f"inactive_drv_{uid}@test.com",
        mobile_number=f"+9187{uid[:8]}",
        password_hash=hash_password("Password123!"),
        role=UserRole.DRIVER,
        is_active=False,
    )
    db_session.add(driver_user)
    await db_session.flush()

    stale_time = datetime.now(timezone.utc) - timedelta(minutes=10)
    jti = f"jti-inactive-{uid}"
    auth_session = AuthSession(
        user_id=driver_user.id,
        company_id=company.id,
        session_jti=jti,
        remember_me=False,
        expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        last_seen_at=stale_time,
    )
    db_session.add(auth_session)
    await db_session.flush()

    token = _make_auth_token(driver_user, jti)
    fake_request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/driver/profile",
            "headers": [(b"authorization", f"Bearer {token}".encode("utf-8"))],
            "query_string": b"",
        }
    )

    auth_session_updates: list[str] = []

    def _capture_sql(conn, cursor, statement, parameters, context, executemany):
        normalized = " ".join(statement.lower().split())
        if normalized.startswith("update auth_sessions") and "last_seen_at" in normalized:
            auth_session_updates.append(statement)

    event.listen(test_engine.sync_engine, "before_cursor_execute", _capture_sql)
    try:
        resolved1 = await get_current_user_allow_inactive(
            request=fake_request,
            token=token,
            db=db_session,
        )
        assert resolved1.id == driver_user.id
        assert len(auth_session_updates) == 1

        resolved2 = await get_current_user_allow_inactive(
            request=fake_request,
            token=token,
            db=db_session,
        )
        assert resolved2.id == driver_user.id
        assert len(auth_session_updates) == 1
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", _capture_sql)


@pytest.mark.asyncio
async def test_touch_auth_session_last_seen_uses_skip_locked_and_commits_on_postgres():
    """
    On PostgreSQL, stale last_seen_at updates must use FOR UPDATE SKIP LOCKED
    and commit immediately so the row lock is never held across the request.
    """
    executed: list[tuple[str, dict]] = []
    committed = False

    class _FakePgSession:
        def get_bind(self):
            return SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

        def in_transaction(self) -> bool:
            return True

        def in_nested_transaction(self) -> bool:
            return False

        async def execute(self, stmt, params=None):
            executed.append((str(stmt), params or {}))

        async def commit(self):
            nonlocal committed
            committed = True

        async def rollback(self):
            pass

    now = datetime.now(timezone.utc)
    auth_session = SimpleNamespace(id=42, last_seen_at=now - timedelta(minutes=6))

    updated = await touch_auth_session_last_seen(_FakePgSession(), auth_session, now=now)
    assert updated is True
    assert committed is True
    assert len(executed) == 1
    sql_text, params = executed[0]
    assert "UPDATE auth_sessions" in sql_text
    assert "FOR UPDATE SKIP LOCKED" in sql_text
    assert "last_seen_at IS NULL OR last_seen_at < :cutoff" in sql_text
    assert params["id"] == 42
    assert params["now"] == now
    assert params["cutoff"] == now - timedelta(minutes=5)


def test_websocket_route_using_real_get_db_connects_without_request_type_error():
    """
    WebSocket endpoints depending directly on database.get_db (without test
    overrides) must connect cleanly without raising:
    TypeError: get_db() missing 1 required positional argument: 'request'
    """
    ws_app = FastAPI()

    @ws_app.websocket("/ws-real-get-db")
    async def ws_endpoint(websocket: WebSocket, db: AsyncSession = Depends(get_db)):
        await websocket.accept()
        await websocket.send_json({"ok": isinstance(db, AsyncSession)})
        await websocket.close()

    with TestClient(ws_app) as tc:
        with tc.websocket_connect("/ws-real-get-db") as ws:
            payload = ws.receive_json()
            assert payload == {"ok": True}


@pytest.mark.asyncio
async def test_app_websocket_endpoints_connect_with_real_get_db():
    """
    Verify FleetGuard's production /api/v1/ws/driver/{id} and /api/v1/ws/fleet/{id}
    routes work with the real database.get_db dependency (no dependency override).
    """
    uid = uuid.uuid4().hex[:8]
    company_id = None
    driver_user_id = None
    manager_user_id = None
    driver_id = None

    async with TestSessionLocal() as setup_db:
        company = Company(
            company_name=f"WS Real DB Co {uid}",
            owner_name="Owner",
            mobile_number=f"+9196{uid[:8]}",
            email=f"ws_owner_{uid}@test.com",
            status=CompanyStatus.ACTIVE,
        )
        setup_db.add(company)
        await setup_db.flush()
        company_id = company.id

        manager = User(
            company_id=company.id,
            full_name="WS Manager",
            email=f"ws_mgr_{uid}@test.com",
            mobile_number=f"+9195{uid[:8]}",
            password_hash=hash_password("Password123!"),
            role=UserRole.FLEET_MANAGER,
            is_active=True,
        )
        driver_user = User(
            company_id=company.id,
            full_name="WS Driver",
            email=f"ws_drv_{uid}@test.com",
            mobile_number=f"+9194{uid[:8]}",
            password_hash=hash_password("Password123!"),
            role=UserRole.DRIVER,
            is_active=True,
        )
        setup_db.add_all([manager, driver_user])
        await setup_db.flush()
        manager_user_id = manager.id
        driver_user_id = driver_user.id

        driver = Driver(
            company_id=company.id,
            user_id=driver_user.id,
            name="WS Driver",
            phone_number=driver_user.mobile_number,
        )
        setup_db.add(driver)
        await setup_db.flush()
        driver_id = driver.id

        mgr_jti = f"ws-mgr-{uid}"
        drv_jti = f"ws-drv-{uid}"
        now = datetime.now(timezone.utc)
        setup_db.add_all(
            [
                AuthSession(
                    session_jti=mgr_jti,
                    user_id=manager.id,
                    company_id=company.id,
                    remember_me=False,
                    expires_at=now + timedelta(days=1),
                ),
                AuthSession(
                    session_jti=drv_jti,
                    user_id=driver_user.id,
                    company_id=company.id,
                    remember_me=False,
                    expires_at=now + timedelta(days=1),
                ),
            ]
        )
        await setup_db.commit()

    mgr_token = _make_auth_token(manager, mgr_jti)
    drv_token = _make_auth_token(driver_user, drv_jti)

    saved_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        assert database.get_db is get_db
        with TestClient(app) as tc:
            with tc.websocket_connect(
                f"/api/v1/ws/driver/{driver_id}?token={drv_token}"
            ) as ws:
                msg = ws.receive_json()
                assert msg["type"] == "connection_established"
                assert msg["driver_id"] == driver_id
                ws.send_json({"type": "ping"})
                assert ws.receive_json() == {"type": "pong"}

            with tc.websocket_connect(
                f"/api/v1/ws/fleet/{company_id}?token={mgr_token}"
            ) as ws:
                msg = ws.receive_json()
                assert msg["type"] == "connection_established"
                ws.send_json({"type": "ping"})
                assert ws.receive_json() == {"type": "pong"}
    finally:
        app.dependency_overrides.update(saved_overrides)
        async with TestSessionLocal() as cleanup_db:
            await cleanup_db.execute(
                delete(AuthSession).where(
                    AuthSession.user_id.in_([driver_user_id, manager_user_id])
                )
            )
            await cleanup_db.execute(delete(Driver).where(Driver.id == driver_id))
            await cleanup_db.execute(
                delete(User).where(User.id.in_([driver_user_id, manager_user_id]))
            )
            await cleanup_db.execute(delete(Company).where(Company.id == company_id))
            await cleanup_db.commit()
