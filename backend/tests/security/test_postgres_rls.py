"""
Negative cross-tenant PostgreSQL Row-Level Security (RLS) tests and session-hook checks.
"""

import os
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import event, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import AsyncAdaptedQueuePool

from config import settings
from database import (
    _apply_tenant_context_after_begin,
    bind_request_tenant_sessions,
    bind_session_tenant,
)


def _to_asyncpg_url(url: str) -> str:
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+asyncpg://", 1)
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+asyncpg://", 1)
    return url


def _resolve_owner_postgres_url() -> str:
    url = (
        os.environ.get("RLS_OWNER_DATABASE_URL")
        or os.environ.get("POSTGRES_TEST_URL")
        or os.environ.get("TEST_DATABASE_URL")
        or settings.DATABASE_URL
        or ""
    )
    if "postgresql" in url or "asyncpg" in url:
        return _to_asyncpg_url(url)
    return ""


def _resolve_app_postgres_url() -> str:
    url = os.environ.get("RLS_APP_DATABASE_URL") or os.environ.get("POSTGRES_APP_URL") or ""
    if "postgresql" in url or "asyncpg" in url:
        return _to_asyncpg_url(url)
    return ""


def _skip_or_fail(reason: str) -> None:
    if os.environ.get("REQUIRE_POSTGRES_RLS") == "1":
        pytest.fail(reason)
    pytest.skip(reason)


async def _prepare_pg_rls_context():
    owner_url = _resolve_owner_postgres_url()
    if not owner_url:
        _skip_or_fail("PostgreSQL URL not configured (running SQLite test suite)")

    owner_engine = create_async_engine(owner_url, poolclass=AsyncAdaptedQueuePool, pool_size=1, max_overflow=0)
    owner_factory = async_sessionmaker(bind=owner_engine, class_=AsyncSession, expire_on_commit=False)

    async with owner_factory() as probe:
        role_row = (
            await probe.execute(
                text(
                    "SELECT current_user AS usr, r.rolsuper, r.rolbypassrls, "
                    "EXISTS(SELECT 1 FROM pg_roles WHERE rolname = 'fleetguard_app') AS has_app_role "
                    "FROM pg_roles r WHERE r.rolname = current_user"
                )
            )
        ).first()
        rls_row = (
            await probe.execute(
                text(
                    "SELECT c.relrowsecurity, c.relforcerowsecurity "
                    "FROM pg_class c WHERE c.relname = 'expenses'"
                )
            )
        ).first()

    if role_row is None:
        await owner_engine.dispose()
        _skip_or_fail("Unable to inspect PostgreSQL role metadata")

    if rls_row is None or not (rls_row.relrowsecurity and rls_row.relforcerowsecurity):
        await owner_engine.dispose()
        _skip_or_fail("PostgreSQL RLS migration not applied to 'expenses' table")

    app_url = _resolve_app_postgres_url()
    app_engine = None
    if app_url:
        app_engine = create_async_engine(app_url, poolclass=AsyncAdaptedQueuePool, pool_size=1, max_overflow=0)
        app_factory = async_sessionmaker(bind=app_engine, class_=AsyncSession, expire_on_commit=False)
        async with app_factory() as app_probe:
            app_role = (
                await app_probe.execute(
                    text(
                        "SELECT current_user AS usr, r.rolsuper, r.rolbypassrls "
                        "FROM pg_roles r WHERE r.rolname = current_user"
                    )
                )
            ).first()
        if app_role is None or app_role.rolsuper or app_role.rolbypassrls:
            await app_engine.dispose()
            await owner_engine.dispose()
            _skip_or_fail("RLS_APP_DATABASE_URL role must not have SUPERUSER or BYPASSRLS")
        use_set_role = False
    else:
        app_factory = owner_factory
        is_privileged = bool(role_row.rolsuper or role_row.rolbypassrls)
        use_set_role = False
        if is_privileged:
            if not role_row.has_app_role:
                await owner_engine.dispose()
                _skip_or_fail(
                    "Connected as PostgreSQL superuser/BYPASSRLS without non-owner 'fleetguard_app' role"
                )
            use_set_role = True

    return owner_engine, owner_factory, app_engine, app_factory, use_set_role


@pytest_asyncio.fixture
async def pg_rls_env():
    owner_engine, owner_factory, app_engine, app_factory, use_set_role = await _prepare_pg_rls_context()

    # Seed two tenants + vehicles + expenses + fuel_states under owner/admin setup
    uid = uuid.uuid4().hex[:8]
    async with owner_factory() as setup_sess:
        comp_a_id = (
            await setup_sess.execute(
                text(
                    "INSERT INTO companies (company_name, owner_name, mobile_number, status) "
                    "VALUES (:n, 'Owner A', :m, 'ACTIVE') RETURNING id"
                ),
                {"n": f"RLS Co A {uid}", "m": f"+9199{uid[:8]}"},
            )
        ).scalar_one()
        comp_b_id = (
            await setup_sess.execute(
                text(
                    "INSERT INTO companies (company_name, owner_name, mobile_number, status) "
                    "VALUES (:n, 'Owner B', :m, 'ACTIVE') RETURNING id"
                ),
                {"n": f"RLS Co B {uid}", "m": f"+9198{uid[:8]}"},
            )
        ).scalar_one()

        # Bind Company A to insert Company A rows
        await setup_sess.execute(
            text("SELECT set_config('app.current_company_id', :cid, true)"),
            {"cid": str(comp_a_id)},
        )
        veh_a_id = (
            await setup_sess.execute(
                text(
                    "INSERT INTO vehicles (registration_number, company_id, status, origin_type, origin_id) "
                    "VALUES (:reg, :cid, 'ACTIVE', 'manual', 'rls_test') RETURNING id"
                ),
                {"reg": f"RLSA{uid[:6].upper()}", "cid": comp_a_id},
            )
        ).scalar_one()
        exp_a_id = (
            await setup_sess.execute(
                text(
                    "INSERT INTO expenses (business_id, company_id, vehicle_id, category, amount, currency, "
                    "status, payment_status, verification_status, expense_date, origin_type, origin_id) "
                    "VALUES (:bid, :cid, :vid, 'FUEL', 1500.0, 'INR', 'APPROVED', 'UNPAID', 'UNVERIFIED', NOW(), 'manual', '1') "
                    "RETURNING id"
                ),
                {"bid": f"EXP-RLSA-{uid}", "cid": comp_a_id, "vid": veh_a_id},
            )
        ).scalar_one()
        await setup_sess.execute(
            text(
                "INSERT INTO fuel_states (vehicle_id, current_level, source, reliability, last_updated_at) "
                "VALUES (:vid, 100.0, 'MANUAL_ENTRY', 'MEDIUM', NOW())"
            ),
            {"vid": veh_a_id},
        )

        # Bind Company B to insert Company B rows
        await setup_sess.execute(
            text("SELECT set_config('app.current_company_id', :cid, true)"),
            {"cid": str(comp_b_id)},
        )
        veh_b_id = (
            await setup_sess.execute(
                text(
                    "INSERT INTO vehicles (registration_number, company_id, status, origin_type, origin_id) "
                    "VALUES (:reg, :cid, 'ACTIVE', 'manual', 'rls_test') RETURNING id"
                ),
                {"reg": f"RLSB{uid[:6].upper()}", "cid": comp_b_id},
            )
        ).scalar_one()
        exp_b_id = (
            await setup_sess.execute(
                text(
                    "INSERT INTO expenses (business_id, company_id, vehicle_id, category, amount, currency, "
                    "status, payment_status, verification_status, expense_date, origin_type, origin_id) "
                    "VALUES (:bid, :cid, :vid, 'FUEL', 2500.0, 'INR', 'APPROVED', 'UNPAID', 'UNVERIFIED', NOW(), 'manual', '1') "
                    "RETURNING id"
                ),
                {"bid": f"EXP-RLSB-{uid}", "cid": comp_b_id, "vid": veh_b_id},
            )
        ).scalar_one()
        await setup_sess.execute(
            text(
                "INSERT INTO fuel_states (vehicle_id, current_level, source, reliability, last_updated_at) "
                "VALUES (:vid, 200.0, 'MANUAL_ENTRY', 'MEDIUM', NOW())"
            ),
            {"vid": veh_b_id},
        )
        await setup_sess.commit()

    yield SimpleNamespace(
        engine=owner_engine,
        session_factory=app_factory,
        owner_session_factory=owner_factory,
        use_set_role=use_set_role,
        comp_a_id=comp_a_id,
        comp_b_id=comp_b_id,
        veh_a_id=veh_a_id,
        veh_b_id=veh_b_id,
        exp_a_id=exp_a_id,
        exp_b_id=exp_b_id,
        uid=uid,
    )

    # Cleanup seeded rows cleanly as owner/migrator
    async with owner_factory() as cleanup:
        for cid in (comp_a_id, comp_b_id):
            await cleanup.execute(
                text("SELECT set_config('app.current_company_id', :cid, true)"),
                {"cid": str(cid)},
            )
            await cleanup.execute(
                text("DELETE FROM fuel_states WHERE vehicle_id IN (SELECT id FROM vehicles WHERE company_id = :cid)"),
                {"cid": cid},
            )
            await cleanup.execute(text("DELETE FROM expenses WHERE company_id = :cid"), {"cid": cid})
            await cleanup.execute(text("DELETE FROM vehicles WHERE company_id = :cid"), {"cid": cid})
        await cleanup.execute(
            text("DELETE FROM companies WHERE id IN (:a, :b)"),
            {"a": comp_a_id, "b": comp_b_id},
        )
        await cleanup.commit()
    if app_engine is not None:
        await app_engine.dispose()
    await owner_engine.dispose()


async def _switch_to_non_owner_if_needed(session: AsyncSession, use_set_role: bool) -> None:
    if use_set_role:
        await session.execute(text("SET LOCAL ROLE fleetguard_app"))


@pytest.mark.postgres_rls
@pytest.mark.asyncio
async def test_rls_unset_company_id_fails_closed(pg_rls_env):
    """Unset app.current_company_id fails closed and returns 0 rows on raw unfiltered SELECT."""
    async with pg_rls_env.session_factory() as session:
        await _switch_to_non_owner_if_needed(session, pg_rls_env.use_set_role)
        exp_rows = (await session.execute(text("SELECT id FROM expenses"))).scalars().all()
        fs_rows = (await session.execute(text("SELECT id FROM fuel_states"))).scalars().all()
        assert exp_rows == []
        assert fs_rows == []


@pytest.mark.postgres_rls
@pytest.mark.asyncio
async def test_rls_tenant_a_sees_only_tenant_a_rows(pg_rls_env):
    """Setting Tenant A returns only Tenant A rows and excludes Tenant B without WHERE clauses."""
    async with pg_rls_env.session_factory() as session:
        session.info["company_id"] = pg_rls_env.comp_a_id
        await _switch_to_non_owner_if_needed(session, pg_rls_env.use_set_role)

        exp_rows = (await session.execute(text("SELECT id, company_id FROM expenses"))).all()
        assert [r.id for r in exp_rows] == [pg_rls_env.exp_a_id]
        assert all(r.company_id == pg_rls_env.comp_a_id for r in exp_rows)

        fs_rows = (await session.execute(text("SELECT vehicle_id FROM fuel_states"))).scalars().all()
        assert fs_rows == [pg_rls_env.veh_a_id]


@pytest.mark.postgres_rls
@pytest.mark.asyncio
async def test_rls_context_survives_mid_request_commit_via_after_begin(pg_rls_env):
    """after_begin hook automatically re-applies SET LOCAL after a mid-request session.commit()."""
    async with pg_rls_env.session_factory() as session:
        session.info["company_id"] = pg_rls_env.comp_a_id
        await _switch_to_non_owner_if_needed(session, pg_rls_env.use_set_role)
        first_ids = (await session.execute(text("SELECT id FROM expenses"))).scalars().all()
        assert first_ids == [pg_rls_env.exp_a_id]

        await session.commit()

        await _switch_to_non_owner_if_needed(session, pg_rls_env.use_set_role)
        second_ids = (await session.execute(text("SELECT id FROM expenses"))).scalars().all()
        assert second_ids == [pg_rls_env.exp_a_id]


@pytest.mark.postgres_rls
@pytest.mark.asyncio
async def test_rls_cross_tenant_insert_rejected_by_with_check(pg_rls_env):
    """Inserting a row with Tenant B's company_id while scoped to Tenant A raises ProgrammingError."""
    async with pg_rls_env.session_factory() as session:
        session.info["company_id"] = pg_rls_env.comp_a_id
        await _switch_to_non_owner_if_needed(session, pg_rls_env.use_set_role)

        with pytest.raises(ProgrammingError):
            await session.execute(
                text(
                    "INSERT INTO expenses (business_id, company_id, vehicle_id, category, amount, currency, "
                    "status, payment_status, verification_status, expense_date, origin_type, origin_id) "
                    "VALUES (:bid, :cid, :vid, 'FUEL', 999.0, 'INR', 'APPROVED', 'UNPAID', 'UNVERIFIED', NOW(), 'manual', '1')"
                ),
                {
                    "bid": f"EXP-FORGED-{pg_rls_env.uid}",
                    "cid": pg_rls_env.comp_b_id,
                    "vid": pg_rls_env.veh_b_id,
                },
            )
        await session.rollback()


@pytest.mark.postgres_rls
@pytest.mark.asyncio
async def test_rls_no_context_bleed_across_pooled_connections(pg_rls_env):
    """Returning a Tenant A connection to the pool and checking out an unscoped session returns 0 rows."""
    async with pg_rls_env.session_factory() as sess_a:
        sess_a.info["company_id"] = pg_rls_env.comp_a_id
        await _switch_to_non_owner_if_needed(sess_a, pg_rls_env.use_set_role)
        assert (await sess_a.execute(text("SELECT id FROM expenses"))).scalars().all() == [
            pg_rls_env.exp_a_id
        ]
        await sess_a.commit()

    async with pg_rls_env.session_factory() as sess_clean:
        await _switch_to_non_owner_if_needed(sess_clean, pg_rls_env.use_set_role)
        assert (await sess_clean.execute(text("SELECT id FROM expenses"))).scalars().all() == []


@pytest.mark.postgres_rls
@pytest.mark.asyncio
async def test_rls_driver_invites_isolated_by_org_id(pg_rls_env):
    """driver_invites enforces strict org_id RLS isolation and fails closed when unset."""
    inv_a_id = str(uuid.uuid4())
    inv_b_id = str(uuid.uuid4())
    code_a = f"RLSA{pg_rls_env.uid[:4].upper()}"
    code_b = f"RLSB{pg_rls_env.uid[:4].upper()}"

    async with pg_rls_env.owner_session_factory() as setup_sess:
        for cid, iid, code in (
            (pg_rls_env.comp_a_id, inv_a_id, code_a),
            (pg_rls_env.comp_b_id, inv_b_id, code_b),
        ):
            await setup_sess.execute(
                text("SELECT set_config('app.current_company_id', :cid, true)"),
                {"cid": str(cid)},
            )
            await setup_sess.execute(
                text(
                    "INSERT INTO driver_invites "
                    "(id, org_id, invite_code, token_hash, max_uses, uses_count, expires_at) "
                    "VALUES (:id, :org_id, :code, 'rls_hash', 1, 0, NOW() + INTERVAL '1 day')"
                ),
                {"id": iid, "org_id": cid, "code": code},
            )
        await setup_sess.commit()

    try:
        # 1. Unset app.current_company_id returns 0 rows
        async with pg_rls_env.session_factory() as sess_unset:
            await _switch_to_non_owner_if_needed(sess_unset, pg_rls_env.use_set_role)
            rows = (await sess_unset.execute(text("SELECT invite_code FROM driver_invites"))).scalars().all()
            assert rows == []

        # 2. Scoped to Tenant A sees only Tenant A invite and rejects cross-org insert
        async with pg_rls_env.session_factory() as sess_a:
            sess_a.info["company_id"] = pg_rls_env.comp_a_id
            await _switch_to_non_owner_if_needed(sess_a, pg_rls_env.use_set_role)
            rows_a = (await sess_a.execute(text("SELECT invite_code FROM driver_invites"))).scalars().all()
            assert rows_a == [code_a]

            with pytest.raises(ProgrammingError):
                await sess_a.execute(
                    text(
                        "INSERT INTO driver_invites "
                        "(id, org_id, invite_code, token_hash, max_uses, uses_count, expires_at) "
                        "VALUES (:id, :org_id, :code, 'forged', 1, 0, NOW() + INTERVAL '1 day')"
                    ),
                    {
                        "id": str(uuid.uuid4()),
                        "org_id": pg_rls_env.comp_b_id,
                        "code": f"FORG{pg_rls_env.uid[:4].upper()}",
                    },
                )
            await sess_a.rollback()
    finally:
        async with pg_rls_env.owner_session_factory() as cleanup:
            for cid in (pg_rls_env.comp_a_id, pg_rls_env.comp_b_id):
                await cleanup.execute(
                    text("SELECT set_config('app.current_company_id', :cid, true)"),
                    {"cid": str(cid)},
                )
                await cleanup.execute(
                    text("DELETE FROM driver_invites WHERE org_id = :cid"),
                    {"cid": cid},
                )
            await cleanup.commit()


@pytest.mark.postgres_rls
@pytest.mark.asyncio
async def test_rls_staged_uploads_isolated_by_org_id(pg_rls_env):
    """staged_uploads enforces strict org_id RLS isolation and fails closed when unset."""
    su_a_id = str(uuid.uuid4())
    su_b_id = str(uuid.uuid4())

    async with pg_rls_env.owner_session_factory() as setup_sess:
        for cid, su_id in (
            (pg_rls_env.comp_a_id, su_a_id),
            (pg_rls_env.comp_b_id, su_b_id),
        ):
            await setup_sess.execute(
                text("SELECT set_config('app.current_company_id', :cid, true)"),
                {"cid": str(cid)},
            )
            await setup_sess.execute(
                text(
                    "INSERT INTO staged_uploads "
                    "(id, org_id, doc_category, storage_path, mime_type, file_size_bytes, status, expires_at) "
                    "VALUES (:id, :org_id, 'RC', :path, 'image/jpeg', 128, 'STAGED', NOW() + INTERVAL '1 day')"
                ),
                {"id": su_id, "org_id": cid, "path": f"staging/{cid}/{su_id}.jpg"},
            )
        await setup_sess.commit()

    try:
        async with pg_rls_env.session_factory() as sess_unset:
            await _switch_to_non_owner_if_needed(sess_unset, pg_rls_env.use_set_role)
            rows = (await sess_unset.execute(text("SELECT id FROM staged_uploads"))).scalars().all()
            assert rows == []

        async with pg_rls_env.session_factory() as sess_a:
            sess_a.info["company_id"] = pg_rls_env.comp_a_id
            await _switch_to_non_owner_if_needed(sess_a, pg_rls_env.use_set_role)
            rows_a = [str(r) for r in (await sess_a.execute(text("SELECT id FROM staged_uploads"))).scalars().all()]
            assert rows_a == [su_a_id]

            with pytest.raises(ProgrammingError):
                await sess_a.execute(
                    text(
                        "INSERT INTO staged_uploads "
                        "(id, org_id, doc_category, storage_path, mime_type, file_size_bytes, status, expires_at) "
                        "VALUES (:id, :org_id, 'RC', 'staging/forged.jpg', 'image/jpeg', 128, 'STAGED', NOW() + INTERVAL '1 day')"
                    ),
                    {"id": str(uuid.uuid4()), "org_id": pg_rls_env.comp_b_id},
                )
            await sess_a.rollback()
    finally:
        async with pg_rls_env.owner_session_factory() as cleanup:
            for cid in (pg_rls_env.comp_a_id, pg_rls_env.comp_b_id):
                await cleanup.execute(
                    text("SELECT set_config('app.current_company_id', :cid, true)"),
                    {"cid": str(cid)},
                )
                await cleanup.execute(
                    text("DELETE FROM staged_uploads WHERE org_id = :cid"),
                    {"cid": cid},
                )
            await cleanup.commit()


@pytest.mark.postgres_rls
@pytest.mark.asyncio
async def test_rls_compliance_alerts_isolated_by_org_id(pg_rls_env):
    """compliance_alerts enforces strict org_id RLS isolation and fails closed when unset."""
    ca_a_id = str(uuid.uuid4())
    ca_b_id = str(uuid.uuid4())

    async with pg_rls_env.owner_session_factory() as setup_sess:
        veh_a_id = (
            await setup_sess.execute(
                text(
                    "INSERT INTO vehicles (registration_number, make, status, company_id, tank_capacity, maintenance_status, temperature_controlled, hazardous_certified, ownership_type) "
                    "VALUES (:reg, 'Tata', 'ACTIVE', :cid, 400, 'NOT_DUE', false, false, 'OWNED') RETURNING id"
                ),
                {"reg": f"RLSA{pg_rls_env.uid[:4].upper()}", "cid": pg_rls_env.comp_a_id},
            )
        ).scalar_one()
        veh_b_id = (
            await setup_sess.execute(
                text(
                    "INSERT INTO vehicles (registration_number, make, status, company_id, tank_capacity, maintenance_status, temperature_controlled, hazardous_certified, ownership_type) "
                    "VALUES (:reg, 'Tata', 'ACTIVE', :cid, 400, 'NOT_DUE', false, false, 'OWNED') RETURNING id"
                ),
                {"reg": f"RLSB{pg_rls_env.uid[:4].upper()}", "cid": pg_rls_env.comp_b_id},
            )
        ).scalar_one()

        for cid, ca_id, vid in (
            (pg_rls_env.comp_a_id, ca_a_id, veh_a_id),
            (pg_rls_env.comp_b_id, ca_b_id, veh_b_id),
        ):
            await setup_sess.execute(
                text("SELECT set_config('app.current_company_id', :cid, true)"),
                {"cid": str(cid)},
            )
            await setup_sess.execute(
                text(
                    "INSERT INTO compliance_alerts "
                    "(id, org_id, vehicle_id, doc_type, expiry_date, status, severity, days_remaining, message) "
                    "VALUES (:id, :org_id, :veh_id, 'INSURANCE', CURRENT_DATE + 5, 'EXPIRING_SOON', 'MEDIUM', 5, 'RLS test')"
                ),
                {"id": ca_id, "org_id": cid, "veh_id": vid},
            )
        await setup_sess.commit()

    try:
        async with pg_rls_env.session_factory() as sess_unset:
            await _switch_to_non_owner_if_needed(sess_unset, pg_rls_env.use_set_role)
            rows = (await sess_unset.execute(text("SELECT id FROM compliance_alerts"))).scalars().all()
            assert rows == []

        async with pg_rls_env.session_factory() as sess_a:
            sess_a.info["company_id"] = pg_rls_env.comp_a_id
            await _switch_to_non_owner_if_needed(sess_a, pg_rls_env.use_set_role)
            rows_a = [
                str(r)
                for r in (await sess_a.execute(text("SELECT id FROM compliance_alerts"))).scalars().all()
            ]
            assert rows_a == [ca_a_id]

            with pytest.raises(ProgrammingError):
                await sess_a.execute(
                    text(
                        "INSERT INTO compliance_alerts "
                        "(id, org_id, vehicle_id, doc_type, expiry_date, status, severity, days_remaining, message) "
                        "VALUES (:id, :org_id, :veh_id, 'PUC', CURRENT_DATE + 3, 'URGENT', 'HIGH', 3, 'Forged')"
                    ),
                    {"id": str(uuid.uuid4()), "org_id": pg_rls_env.comp_b_id, "veh_id": veh_b_id},
                )
            await sess_a.rollback()
    finally:
        async with pg_rls_env.owner_session_factory() as cleanup:
            for cid in (pg_rls_env.comp_a_id, pg_rls_env.comp_b_id):
                await cleanup.execute(
                    text("SELECT set_config('app.current_company_id', :cid, true)"),
                    {"cid": str(cid)},
                )
                await cleanup.execute(
                    text("DELETE FROM compliance_alerts WHERE org_id = :cid"),
                    {"cid": cid},
                )
                await cleanup.execute(
                    text("DELETE FROM vehicles WHERE company_id = :cid AND registration_number LIKE 'RLS%'"),
                    {"cid": cid},
                )
            await cleanup.commit()


def test_after_begin_hook_respects_dialect_and_sets_local_config():
    """Unit check: after_begin skips non-PostgreSQL dialects and calls set_config(..., true) on Postgres."""
    executed: list[tuple[str, dict]] = []

    class _MockConn:
        def __init__(self, dialect_name: str) -> None:
            self.dialect = SimpleNamespace(name=dialect_name)

        def execute(self, stmt, params=None):
            executed.append((str(stmt), params or {}))

    class _MockSession:
        def __init__(self, info: dict) -> None:
            self.info = info

    assert event.contains(Session, "after_begin", _apply_tenant_context_after_begin)

    # 1. SQLite dialect: must execute nothing
    _apply_tenant_context_after_begin(_MockSession({"company_id": 7}), None, _MockConn("sqlite"))
    assert executed == []

    # 2. PostgreSQL without company_id: must execute nothing
    _apply_tenant_context_after_begin(_MockSession({}), None, _MockConn("postgresql"))
    assert executed == []

    # 3. PostgreSQL with company_id: must execute transaction-local set_config
    _apply_tenant_context_after_begin(_MockSession({"company_id": 42}), None, _MockConn("postgresql"))
    assert len(executed) == 1
    assert "set_config('app.current_company_id', :cid, true)" in executed[0][0]
    assert executed[0][1] == {"cid": "42"}


@pytest.mark.asyncio
async def test_bind_request_tenant_sessions_sets_info_and_active_pg_tx():
    """Verify request-level binding stores company_id on all request sessions and runs set_config if active."""

    class _FakeSession:
        def __init__(self, dialect_name: str, active: bool) -> None:
            self.info = {}
            self._dialect = dialect_name
            self._active = active
            self.calls: list[tuple[str, dict]] = []

        def get_bind(self):
            return SimpleNamespace(dialect=SimpleNamespace(name=self._dialect))

        def in_transaction(self) -> bool:
            return self._active

        async def execute(self, stmt, params=None):
            self.calls.append((str(stmt), params or {}))

    req = SimpleNamespace(state=SimpleNamespace(_tenant_sessions=[]))
    db_sess = _FakeSession("postgresql", active=True)
    uow_sess = _FakeSession("postgresql", active=False)
    sqlite_sess = _FakeSession("sqlite", active=True)
    req.state._tenant_sessions.extend([uow_sess, sqlite_sess])

    await bind_request_tenant_sessions(req, db_sess, 88)

    assert req.state.company_id == 88
    assert db_sess.info["company_id"] == 88
    assert uow_sess.info["company_id"] == 88
    assert sqlite_sess.info["company_id"] == 88

    # Active PostgreSQL session gets immediate set_config; inactive & sqlite do not
    assert len(db_sess.calls) == 1
    assert "set_config('app.current_company_id', :cid, true)" in db_sess.calls[0][0]
    assert db_sess.calls[0][1] == {"cid": "88"}
    assert uow_sess.calls == []
    assert sqlite_sess.calls == []

    # Direct bind_session_tenant ignores None cleanly
    await bind_session_tenant(uow_sess, None)
    assert uow_sess.info["company_id"] == 88
