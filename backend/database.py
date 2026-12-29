"""
FleetGuard — Database Engine & Session Management
Async SQLAlchemy setup with session dependency injection for FastAPI.
"""

from contextlib import asynccontextmanager
import logging
from fastapi import Request
from starlette.requests import HTTPConnection
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Session
from typing import AsyncGenerator, AsyncIterator, Any, Optional

from config import settings


from sqlalchemy.pool import NullPool
import os
import uuid

import sys
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.dialects.postgresql import JSONB

@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(type_, compiler, **kw):
    return "JSON"

# --- Hard Safety Guard for Testing ---
import re

def _mask_db_url(url: str) -> str:
    if not url:
        return ""
    return re.sub(r"://([^:@]+):([^@]+)@", r"://\1:***@", url)

def _validate_approved_test_database(url: str) -> None:
    masked = _mask_db_url(url)
    url_lower = url.lower()
    forbidden = [
        "supabase",
        "pooler",
        "aws-",
        "rds.amazonaws",
        "azure",
        "gcp",
        "neon.tech",
        "elephantsql",
        "render.com",
        "railway.app",
        "lckabcseysgzlvkjpgtg",
    ]
    for f in forbidden:
        if f in url_lower:
            raise RuntimeError(
                f"CRITICAL SAFETY VIOLATION: Refusing to create database engine pointing to cloud/production ({masked}) during tests!"
            )
    is_approved_sqlite = "sqlite" in url_lower and ("test" in url_lower or ":memory:" in url_lower)
    is_approved_local_pg = (
        ("postgresql" in url_lower or "asyncpg" in url_lower)
        and ("localhost" in url_lower or "127.0.0.1" in url_lower)
        and "test" in url_lower
    )
    if not (is_approved_sqlite or is_approved_local_pg):
        raise RuntimeError(
            f"CRITICAL SAFETY VIOLATION: Database URL '{masked}' is not an approved isolated test database! "
            "Tests are strictly restricted to isolated test databases (e.g. SQLite test_db or local localhost test DB)."
        )

db_url = settings.DATABASE_URL
if os.environ.get("TESTING") == "True" or "pytest" in sys.modules:
    _validate_approved_test_database(db_url)

# --- Engine ---
connect_args = {}
if "postgresql" in db_url or "asyncpg" in db_url:
    connect_args = {
        "statement_cache_size": 0,
        "prepared_statement_cache_size": 0,
        "prepared_statement_name_func": lambda: f"__asyncpg_{uuid.uuid4()}__",
        "command_timeout": 15,
    }
elif "sqlite" in db_url:
    connect_args = {
        "check_same_thread": False,
        "timeout": 30,
    }

# Automatically use Supabase pooler transaction mode (port 6543) if session mode (port 5432) is configured
if ".pooler.supabase.com:5432" in db_url:
    db_url = db_url.replace(".pooler.supabase.com:5432", ".pooler.supabase.com:6543")

_is_tx_pooler = ".pooler.supabase.com" in db_url or ":6543" in db_url

engine_kwargs = {
    "echo": settings.DEBUG,
    # Skip redundant SELECT 1 pre-ping per checkout on PgBouncer transaction pooler (saves 1 WAN RTT per request)
    "pool_pre_ping": not _is_tx_pooler,
}
if connect_args:
    engine_kwargs["connect_args"] = connect_args

if "sqlite" in db_url:
    if ":memory:" in db_url:
        from sqlalchemy.pool import StaticPool
        engine_kwargs["poolclass"] = StaticPool
    else:
        engine_kwargs["poolclass"] = NullPool
elif os.environ.get("OTP_MOCK_MODE") == "True":
    engine_kwargs["poolclass"] = NullPool
else:
    # Size pool cleanly for concurrent dashboard API fan-out without exceeding Supabase pooler limits
    engine_kwargs["pool_size"] = 10
    engine_kwargs["max_overflow"] = 10
    engine_kwargs["pool_timeout"] = 30
    engine_kwargs["pool_recycle"] = 300

engine = create_async_engine(
    db_url,
    **engine_kwargs
)

# --- Session Factory ---
async_session_factory = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)
AsyncSessionLocal = async_session_factory



# --- Declarative Base ---
class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""
    pass


@event.listens_for(Session, "after_begin")
def _apply_tenant_context_after_begin(
    session: Session,
    transaction: Any,
    connection: Any,
) -> None:
    """
    Bind app.current_company_id via transaction-scoped set_config(..., true)
    at the start of every PostgreSQL transaction when session.info['company_id'] is set.
    Ensures mid-request commits automatically re-apply SET LOCAL on subsequent transactions.
    """
    if connection.dialect.name != "postgresql":
        return
    company_id = session.info.get("company_id")
    if company_id is None:
        return
    connection.execute(
        text("SELECT set_config('app.current_company_id', :cid, true)"),
        {"cid": str(int(company_id))},
    )


async def bind_session_tenant(
    session: Any,
    company_id: Optional[int],
) -> None:
    """
    Attach company_id to session.info for future transactions and immediately apply
    SET LOCAL on PostgreSQL if a transaction is already active on this session.
    Accepts either an AsyncSession or a UnitOfWork wrapper.
    """
    if session is None or company_id is None:
        return
    target = getattr(session, "session", None) or getattr(session, "_session", None) or session
    cid_int = int(company_id)
    target.info["company_id"] = cid_int
    bind = target.get_bind() if hasattr(target, "get_bind") else None
    if bind is not None and bind.dialect.name == "postgresql" and target.in_transaction():
        await target.execute(
            text("SELECT set_config('app.current_company_id', :cid, true)"),
            {"cid": str(cid_int)},
        )


def _register_request_session(request: Optional[HTTPConnection], session: AsyncSession) -> None:
    if request is None:
        return
    sessions = getattr(request.state, "_tenant_sessions", None)
    if sessions is None:
        sessions = []
        request.state._tenant_sessions = sessions
    if session not in sessions:
        sessions.append(session)


async def bind_request_tenant_sessions(
    request: Optional[HTTPConnection],
    primary_session: AsyncSession,
    company_id: Optional[int],
) -> None:
    """Bind authenticated tenant company_id across all sessions opened during the request."""
    if company_id is None:
        return
    if request is not None:
        request.state.company_id = int(company_id)
        sessions = list(getattr(request.state, "_tenant_sessions", []) or [])
    else:
        sessions = []
    if primary_session not in sessions:
        sessions.append(primary_session)
    for sess in sessions:
        await bind_session_tenant(sess, company_id)


async def set_tenant_context(
    session: AsyncSession,
    company_id: Optional[int] = None,
    is_super_admin: bool = False
) -> None:
    """
    Sets PostgreSQL session configuration variables for Row-Level Security (RLS).
    Uses transaction-scoped set_config(..., true) so pooled connections never bleed context.
    Gracefully ignored on non-PostgreSQL dialects (e.g. SQLite).
    """
    try:
        if company_id is not None:
            session.info["company_id"] = int(company_id)
        else:
            session.info.pop("company_id", None)

        bind = session.get_bind()
        if bind is None or bind.dialect.name != "postgresql":
            return

        if is_super_admin:
            await session.execute(text("SELECT set_config('app.is_super_admin', 'true', true);"))
            await session.execute(text("SELECT set_config('app.current_company_id', '0', true);"))
        elif company_id is not None:
            await session.execute(text("SELECT set_config('app.is_super_admin', 'false', true);"))
            await session.execute(
                text("SELECT set_config('app.current_company_id', :cid, true);"),
                {"cid": str(int(company_id))},
            )
        else:
            await session.execute(text("SELECT set_config('app.is_super_admin', 'false', true);"))
            await session.execute(text("SELECT set_config('app.current_company_id', '', true);"))
    except Exception as exc:
        logging.getLogger("fleetguard.db").warning(
            "Failed to configure database tenant context (company_id=%s): %s",
            company_id,
            exc,
        )


# --- Dependency ---
async def get_db(request: HTTPConnection = None) -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency that yields an async database session.
    Accepts HTTPConnection so FastAPI injects Request for HTTP routes and WebSocket for WS routes.
    Automatically commits on success, rolls back on exception, and closes.
    """
    async with async_session_factory() as session:
        _register_request_session(request, session)
        company_id = getattr(request.state, "company_id", None) if request is not None else None
        await bind_session_tenant(session, company_id)
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()

async def get_uow(request: HTTPConnection = None) -> AsyncGenerator[Any, None]:
    """
    FastAPI dependency that yields a UnitOfWork.
    """
    from infrastructure.uow import SqlAlchemyUnitOfWork
    async with SqlAlchemyUnitOfWork(async_session_factory) as uow:
        _register_request_session(request, uow.session)
        company_id = getattr(request.state, "company_id", None) if request is not None else None
        await bind_session_tenant(uow.session, company_id)
        yield uow
        # We DO NOT auto-commit UoW here to force explicit commits by services/routers
        # Note: Depending on strategy, some teams auto-commit. For now, we yield UoW.


async def get_read_uow(request: HTTPConnection = None) -> AsyncGenerator[Any, None]:
    """
    FastAPI dependency that yields a UnitOfWork for read-only routes.
    Creates a session, wraps it in a RepositoryRegistry-compatible UoW,
    and auto-commits on success (like get_db).
    """
    from infrastructure.uow import AbstractUnitOfWork, RepositoryRegistry

    class _SessionUoW(AbstractUnitOfWork):
        """Lightweight UoW wrapping a single session for read-only API endpoints."""
        def __init__(self, session: AsyncSession):
            self._session = session
            self.session = session
            self.repositories = RepositoryRegistry(session)

        async def commit(self):
            await self._session.commit()

        async def rollback(self):
            await self._session.rollback()

    async with async_session_factory() as session:
        _register_request_session(request, session)
        company_id = getattr(request.state, "company_id", None) if request is not None else None
        await bind_session_tenant(session, company_id)
        uow = _SessionUoW(session)
        try:
            yield uow
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


@asynccontextmanager
async def open_read_uow(company_id: Optional[int] = None) -> AsyncIterator[Any]:
    """
    Open an independent, short-lived read-only UoW scoped to `company_id`.
    Applies `bind_session_tenant` so Postgres RLS (`SET LOCAL app.current_company_id`)
    holds on this dedicated connection without sharing an AsyncSession across coroutines.
    """
    from infrastructure.uow import AbstractUnitOfWork, RepositoryRegistry

    class _ScopedReadUoW(AbstractUnitOfWork):
        def __init__(self, session: AsyncSession):
            self._session = session
            self.session = session
            self.repositories = RepositoryRegistry(session)

        async def commit(self):
            await self._session.commit()

        async def rollback(self):
            await self._session.rollback()

    async with async_session_factory() as session:
        await bind_session_tenant(session, company_id)
        uow = _ScopedReadUoW(session)
        try:
            yield uow
        finally:
            await session.rollback()
            await session.close()





# --- Table Management ---
async def create_all_tables() -> None:
    """Create all tables defined by ORM models. Primarily used for isolated test environments."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)



async def drop_all_tables() -> None:
    """Drop all tables. Use with caution — for dev/testing only."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
