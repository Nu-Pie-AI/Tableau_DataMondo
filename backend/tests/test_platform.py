"""The contract v1 basics: health, the signed pass, organizations, deletion events.
Keep these when you replace the example feature."""

from __future__ import annotations

import json
import uuid

import httpx
from datamondo_agent_kit import KeySet
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.config import Settings
from app.main import create_app
from app.tableau_builder.models import Dashboard, DashboardVersion, Dataset
from tests.conftest import JWKS_URL, ORG_A, ORG_B, PEOPLE
from tests.helpers import SAMPLE_CSV


async def test_health_reports_contract_version(client):
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "contract_version": 1,
        "checks": {
            "settings": "ok",
            "signing_keys": "ok",
            "database": "ok",
            "database_link": "unencrypted",  # the local test database; refused when deployed
        },
    }


async def _health(db, platform, *, keys_status: int = 200, **settings) -> httpx.Response:
    """Health of an app built with the given settings and a JWKS answer of ``keys_status``."""
    jwks = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(keys_status, json={"keys": []}))
    )
    values = {"app_env": "test", "database_url": None, "agent_slug": "tableau-builder", **settings}
    app = create_app(
        Settings(_env_file=None, **values),
        session_factory=db,
        platform=platform,
        keys=KeySet(JWKS_URL, http=jwks),
    )
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://agent") as c:
            response = await c.get("/health")
    await jwks.aclose()
    return response


async def test_health_fails_when_settings_are_run_together(db, platform):
    # A hand deploy once joined two settings into AGENT_SLUG; sign-in then failed for everyone.
    response = await _health(db, platform, agent_slug="tableau-builder PLATFORM_BASE_URL=https://x")

    assert response.status_code == 503
    assert response.json()["checks"]["settings"] == "AGENT_SLUG must be 'tableau-builder'"


async def test_health_fails_when_deployed_with_the_local_platform_address(db, platform):
    response = await _health(db, platform, app_env="staging")

    assert response.status_code == 503
    assert "PLATFORM_BASE_URL" in response.json()["checks"]["settings"]


async def test_health_fails_when_signing_keys_cannot_load(db, platform):
    response = await _health(db, platform, keys_status=503)

    assert response.status_code == 503
    assert "signing keys" in response.json()["checks"]["signing_keys"]


async def test_health_refuses_an_unencrypted_database_link_when_deployed(db, platform):
    response = await _health(
        db, platform, app_env="staging", platform_base_url="https://platform.test"
    )

    assert response.status_code == 503
    assert "not encrypted" in response.json()["checks"]["database"]


async def test_a_request_without_a_pass_is_refused(client):
    response = await client.get("/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "pass_invalid"


async def test_a_pass_for_another_agent_is_refused(client, signer):
    token = signer.mint("ana", org=ORG_A, role="member", audience="another-agent")
    response = await client.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


async def test_a_personal_account_is_told_it_needs_an_organization(client, as_):
    response = await client.get("/me", headers=as_("ana", org=None, role="user"))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "organization_required"


async def test_owner_and_admin_roles_are_admins(client, as_):
    for role, expected in (("owner", True), ("admin", True), ("member", False)):
        body = (await client.get("/me", headers=as_("ana", role=role))).json()
        assert body["access"]["is_admin"] is expected
        assert body["person"]["user_id"] == str(PEOPLE["ana"])


async def _send_event(client, signer, event_type: str, subject: uuid.UUID):
    event_id = str(uuid.uuid4())
    field = "organization_id" if "organization" in event_type else "user_id"
    body = json.dumps(
        {
            "id": event_id,
            "type": event_type,
            "occurred_at": "2026-12-05T10:00:00Z",
            "data": {field: str(subject)},
        }
    ).encode()
    return await client.post(
        "/platform/events",
        content=body,
        headers={"X-DM-Event-Signature": signer.sign_event(event_id, body)},
    )


async def _upload(client, headers) -> dict:
    files = {"file": ("orders.csv", SAMPLE_CSV.read_bytes(), "text/csv")}
    response = await client.post("/datasets", files=files, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def test_organization_deleted_removes_only_that_organization(client, as_, signer, db):
    await _upload(client, as_("ana"))
    await _upload(client, as_("cat", org=ORG_B))
    storage = client.app.state.storage
    response = await _send_event(client, signer, "organization.deleted", ORG_A)
    assert response.status_code == 200
    async with db() as session:
        for table in (Dataset, Dashboard, DashboardVersion):
            assert (await session.scalars(select(table.org_id))).all() == [ORG_B]
    assert not storage.org_dir(ORG_A).exists()
    assert storage.org_dir(ORG_B).exists()
    # Safe to receive twice.
    assert (await _send_event(client, signer, "organization.deleted", ORG_A)).status_code == 200


async def test_user_deleted_removes_their_private_dashboards(client, as_, signer, db):
    await _upload(client, as_("ana"))
    await _upload(client, as_("bea"))
    response = await _send_event(client, signer, "user.deleted", PEOPLE["ana"])
    assert response.status_code == 200
    async with db() as session:
        owners = (await session.scalars(select(Dashboard.owner_user_id))).all()
        assert owners == [PEOPLE["bea"]]
        assert len((await session.scalars(select(Dataset))).all()) == 1


async def test_an_unsigned_event_is_refused(client):
    response = await client.post("/platform/events", content=b"{}")
    assert response.status_code == 401


def test_an_encrypted_driver_connection_is_recognised():
    # Behind Neon's pooler PostgreSQL reports no TLS; the agent's own connection is what counts.
    from app.main import encrypted_driver_connection

    class Transport:
        def __init__(self, ssl):
            self.ssl = ssl

        def get_extra_info(self, name):
            return self.ssl if name == "ssl_object" else None

    class Driver:
        def __init__(self, ssl):
            self._transport = Transport(ssl)

    assert encrypted_driver_connection(Driver(object()))
    assert not encrypted_driver_connection(Driver(None))
    assert not encrypted_driver_connection(object())
