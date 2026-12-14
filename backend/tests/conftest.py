"""Fixtures: the agent runs as it does on the platform.

Requests carry DataMondo signed passes minted by a test signing key, DataMondo's member
directory and AI gateway are a fake ``platform``, and data lives in the test schema
(``TEST_DATABASE_SCHEMA``, default ``agent_tableau_builder_test``), emptied after each test.

In a test, ``client.get("/me", headers=as_("ana"))`` calls as Ana in organization A;
``as_("cat", org=ORG_B)`` as Cat in organization B; ``as_("ana", role="admin")`` as an admin.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from datamondo_agent_kit import KeySet
from datamondo_agent_kit.db import create_agent_engine
from httpx import ASGITransport, AsyncClient
from jwt.algorithms import ECAlgorithm
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.models import Base
from app.main import create_app
from tests.fakes import FakePlatform

BACKEND = Path(__file__).resolve().parents[1]
SLUG = "tableau-builder"
JWKS_URL = "http://platform.test/.well-known/agent-jwks.json"

ORG_A = uuid.uuid5(uuid.NAMESPACE_URL, "tableau-builder-test/org-a")
ORG_B = uuid.uuid5(uuid.NAMESPACE_URL, "tableau-builder-test/org-b")
PEOPLE = {
    name: uuid.uuid5(uuid.NAMESPACE_URL, f"tableau-builder-test/{name}")
    for name in ("ana", "bea", "ben", "cat")
}


class Signer:
    """Plays DataMondo's signing key: serves JWKS, mints request passes, signs events."""

    def __init__(self) -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.kid = f"test-{uuid.uuid4().hex[:8]}"

    def jwks(self) -> dict:
        jwk = json.loads(ECAlgorithm.to_jwk(self.key.public_key()))
        jwk.update({"kid": self.kid, "use": "sig", "alg": "ES256"})
        return {"keys": [jwk]}

    def mint(self, user: str, *, org: uuid.UUID | None, role: str, audience: str = SLUG) -> str:
        now = int(time.time())
        claims = {
            "iss": "datamondo",
            "aud": audience,
            "sub": str(PEOPLE[user]),
            "account_type": "organization" if org else "personal",
            "org_id": str(org) if org else None,
            "team_id": None,
            "project_id": None,
            "roles": [role],
            "capabilities": ["ai.invoke", "org_shared_resources"],
            "kind": "request",
            "jti": str(uuid.uuid4()),
            "iat": now,
            "exp": now + 300,
            "email": f"{user}@test.local",
            "name": user.title(),
        }
        return jwt.encode(claims, self.key, algorithm="ES256", headers={"kid": self.kid})

    def sign_event(self, event_id: str, body: bytes) -> str:
        now = int(time.time())
        claims = {
            "iss": "datamondo",
            "aud": SLUG,
            "kind": "event",
            "jti": event_id,
            "body_sha256": hashlib.sha256(body).hexdigest(),
            "iat": now,
            "exp": now + 300,
        }
        return jwt.encode(claims, self.key, algorithm="ES256", headers={"kid": self.kid})


@pytest.fixture(scope="session")
def signer() -> Signer:
    return Signer()


@pytest.fixture
def as_(signer: Signer):
    def headers(user: str, *, org: uuid.UUID | None = ORG_A, role: str = "member") -> dict:
        return {"Authorization": f"Bearer {signer.mint(user, org=org, role=role)}"}

    return headers


# ---- Database --------------------------------------------------------------------------------


def _database() -> tuple[str, str]:
    settings = Settings(_env_file=BACKEND / ".env")
    if settings.database_url is None:
        pytest.skip("Set DATABASE_URL in backend/.env to run the database tests")
    schema = os.environ.get("TEST_DATABASE_SCHEMA") or "agent_tableau_builder_test"
    if not schema.endswith("_test"):
        raise RuntimeError("Tests empty their schema; TEST_DATABASE_SCHEMA must end with _test")
    return settings.database_url.get_secret_value(), schema


@pytest.fixture(scope="session")
def migrated_schema() -> tuple[str, str]:
    url, schema = _database()
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-x", f"schema={schema}", "upgrade", "head"],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        timeout=300,
    )
    if result.returncode != 0:
        pytest.fail(f"Migrating the test schema failed:\n{(result.stderr or result.stdout)[-600:]}")
    return url, schema


@pytest.fixture(scope="session")
async def session_factory(migrated_schema) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    url, schema = migrated_schema
    engine = create_agent_engine(url, schema, application_name="tableau-builder-tests")
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def db(session_factory) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    yield session_factory
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    async with session_factory() as session, session.begin():
        await session.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


# ---- App -------------------------------------------------------------------------------------


@pytest.fixture
def platform() -> FakePlatform:
    return FakePlatform(people={name: (uid, name.title()) for name, uid in PEOPLE.items()})


@pytest.fixture
async def client(db, platform, signer, tmp_path) -> AsyncIterator[AsyncClient]:
    jwks = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=signer.jwks()))
    )
    app = create_app(
        Settings(
            _env_file=None,
            app_env="test",
            database_url=None,
            agent_slug=SLUG,
            storage_dir=str(tmp_path / "storage"),
        ),
        session_factory=db,
        platform=platform,
        keys=KeySet(JWKS_URL, http=jwks),
    )
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://agent") as c:
            c.app = app  # type: ignore[attr-defined]
            yield c
    await jwks.aclose()
