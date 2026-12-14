"""Tableau Builder: a standalone service on the DataMondo agent platform (contract v1).

DataMondo forwards ``/api/v1/agents/tableau-builder/<path>`` here as ``/<path>`` with a signed pass.
AI calls go back through DataMondo's AI gateway; data lives in the agent's own schema.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from datamondo_agent_kit import (
    CONTRACT_VERSION,
    SIGNATURE_HEADER,
    EventVerifier,
    KeySet,
    PassError,
    PassVerifier,
    PlatformClient,
)
from datamondo_agent_kit.db import create_agent_engine
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.exceptions import error_response, register_exception_handlers
from app.tableau_builder import events
from app.tableau_builder.router import router as feature_router
from app.tableau_builder.storage import Storage

SessionFactory = async_sessionmaker[AsyncSession]

# No server address means a local socket (Cloud SQL's /cloudsql connector); otherwise the link
# should use TLS. A pooler (Neon, PgBouncer) may end TLS before PostgreSQL, so pg_stat_ssl can say
# "no TLS" for an encrypted link: the agent's own connection is checked too.
DATABASE_LINK_SQL = """
SELECT inet_server_addr() IS NULL AS socket,
       COALESCE((SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()), false) AS tls
"""


def encrypted_driver_connection(driver_connection: Any) -> bool:
    """Whether the agent's own database connection (asyncpg) uses TLS."""
    transport = getattr(driver_connection, "_transport", None)
    return bool(transport is not None and transport.get_extra_info("ssl_object") is not None)


def create_app(
    settings: Settings | None = None,
    *,
    session_factory: SessionFactory | None = None,
    platform: Any = None,
    keys: KeySet | None = None,
) -> FastAPI:
    """Build the app. Tests pass their own session factory, platform client and keys."""
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = None
        factory = session_factory
        if factory is None:
            if settings.database_url is None:
                raise RuntimeError("Set DATABASE_URL in backend/.env")
            engine = create_agent_engine(
                settings.database_url.get_secret_value(),
                settings.database_schema,
                application_name=settings.agent_slug,
            )
            factory = async_sessionmaker(engine, expire_on_commit=False)
        key_set = keys or KeySet(settings.jwks_url)
        client = platform or PlatformClient(settings.platform_base_url)
        app.state.settings = settings
        app.state.session_factory = factory
        app.state.platform = client
        app.state.key_set = key_set
        app.state.storage = Storage(settings.storage_root)
        app.state.pass_verifier = PassVerifier(key_set, settings.agent_slug)
        app.state.event_verifier = EventVerifier(key_set, settings.agent_slug)
        try:
            yield
        finally:
            if platform is None:
                await client.aclose()
            if engine is not None:
                await engine.dispose()

    app = FastAPI(title="Tableau Builder", lifespan=lifespan)
    register_exception_handlers(app)

    @app.middleware("http")
    async def request_id(request: Request, call_next):
        request.state.request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    # Cloud Run's front end answers some paths ending in "z" itself, so DataMondo checks /health.
    @app.get("/health")
    async def health(request: Request) -> JSONResponse:
        """Contract v1: DataMondo hides the agent while this fails.

        Also checks what a deploy can get wrong: the settings, DataMondo's signing keys (sign-in
        fails without them) and that the database link is encrypted. Reports no addresses or
        secrets: only DataMondo's API account and the project's own team can call it.
        """
        state = request.app.state
        checks: dict[str, str] = {}
        problems = state.settings.problems()
        checks["settings"] = "; ".join(problems) if problems else "ok"
        try:
            await state.key_set.ensure_loaded()
            checks["signing_keys"] = "ok"
        except PassError:
            checks["signing_keys"] = (
                "could not load DataMondo's signing keys: check PLATFORM_BASE_URL"
            )
        try:
            async with state.session_factory() as session:
                row = (await session.execute(text(DATABASE_LINK_SQL))).one()
                raw = await (await session.connection()).get_raw_connection()
                client_tls = encrypted_driver_connection(raw.driver_connection)
            checks["database"] = "ok"
            if row.tls or client_tls:
                link = "encrypted"
            else:
                link = "local socket" if row.socket else "unencrypted"
            checks["database_link"] = link
            if link == "unencrypted" and state.settings.app_env in ("staging", "production"):
                checks["database"] = "the database connection is not encrypted: require TLS"
        except Exception:
            checks["database"] = "unavailable"
        healthy = all(checks[name] == "ok" for name in ("settings", "signing_keys", "database"))
        return JSONResponse(
            {
                "status": "ok" if healthy else "unavailable",
                "contract_version": CONTRACT_VERSION,
                "checks": checks,
            },
            status_code=200 if healthy else 503,
        )

    @app.post("/platform/events")
    async def platform_event(request: Request) -> JSONResponse:
        """Signed deletion events from DataMondo; unknown event types are acknowledged."""
        try:
            event = await request.app.state.event_verifier.verify(
                await request.body(), request.headers.get(SIGNATURE_HEADER)
            )
        except PassError as exc:
            return error_response(request, exc.code, exc.message, exc.status)
        factory = request.app.state.session_factory
        subject = event.subject_id
        if event.type == "organization.deleted" and subject is not None:
            await events.delete_organization(factory, request.app.state.storage, subject)
        elif event.type == "user.deleted" and subject is not None:
            await events.forget_user(factory, request.app.state.storage, subject)
        return JSONResponse({"ok": True, "event_id": event.id})

    app.include_router(feature_router)
    return app


def run() -> None:
    """``python -m app.main``: serve on 127.0.0.1 (port 8120) for the local stand-in."""
    import uvicorn

    uvicorn.run("app.main:create_app", factory=True, host="127.0.0.1", port=Settings().port)


if __name__ == "__main__":
    run()
