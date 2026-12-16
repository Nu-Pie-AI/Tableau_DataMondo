"""Sharing, admins, copies, version history and DataMondo items (docs/spec.md sections 2, 4)."""

from __future__ import annotations

import pytest
from datamondo_agent_kit import GatewayError

from tests.conftest import ORG_B, PEOPLE
from tests.test_dashboards import upload
from tests.test_platform import _send_event


@pytest.fixture
async def made(client, as_, platform):
    platform.models = []  # no AI: the rule-based dashboard
    response = await upload(client, as_("ana"))
    assert response.status_code == 201, response.text
    return response.json()["dashboard"]


def url(made, path=""):
    return f"/dashboards/{made['id']}{path}"


async def share(client, as_, made, *, org=False, people=(), who="ana"):
    ids = [str(PEOPLE[p]) for p in people]
    return await client.put(url(made, "/sharing"), json={"org": org, "user_ids": ids},
                            headers=as_(who))  # fmt: skip


async def titles(client, headers):
    return [d["title"] for d in (await client.get("/dashboards", headers=headers)).json()[
        "dashboards"]]  # fmt: skip


async def test_a_new_dashboard_is_private_to_its_owner(client, as_, made):
    assert made["owner"] == {"user_id": str(PEOPLE["ana"]), "name": "Ana"}
    assert made["access"] == {"edit": True, "delete": True, "share": True}
    assert made["sharing"] == {"org": False, "people": []}
    assert await titles(client, as_("bea")) == []
    assert (await client.get(url(made), headers=as_("bea"))).status_code == 404
    assert (await client.get(url(made, "/versions"), headers=as_("bea"))).status_code == 404


async def test_shared_with_a_colleague_they_can_see_download_and_copy_but_not_change(
    client, as_, made
):
    shared = await share(client, as_, made, people=["bea"])
    assert shared.status_code == 200, shared.text
    assert shared.json()["dashboard"]["sharing"]["people"] == [
        {"user_id": str(PEOPLE["bea"]), "name": "Bea"}
    ]

    listed = (await client.get("/dashboards", headers=as_("bea"))).json()["dashboards"]
    assert [(d["mine"], d["shared"], d["owner"]["name"]) for d in listed] == [(False, True, "Ana")]
    seen = (await client.get(url(made), headers=as_("bea"))).json()["dashboard"]
    assert seen["access"] == {"edit": False, "delete": False, "share": False}
    assert seen["sharing"] is None and seen["can_undo"] is False
    assert (await client.get(url(made, "/data"), headers=as_("bea"))).status_code == 200
    assert (await client.post(url(made, "/export"), headers=as_("bea"))).status_code == 200

    ops = [{"op": "set_title", "title": "Mine now"}]
    refused = [
        await client.post(url(made, "/ops"), json={"ops": ops, "base_version": 1},
                          headers=as_("bea")),
        await client.post(url(made, "/chat"), json={"message": "hi", "base_version": 1},
                          headers=as_("bea")),
        await client.post(url(made, "/undo"), headers=as_("bea")),
        await client.get(url(made, "/chat"), headers=as_("bea")),
        await client.put(url(made, "/sharing"), json={"org": True, "user_ids": []},
                         headers=as_("bea")),
        await client.delete(url(made), headers=as_("bea")),
    ]  # fmt: skip
    assert [r.status_code for r in refused] == [403] * 6
    assert refused[0].json()["error"] == {
        "code": "read_only",
        "message": "Only Ana can change this dashboard. Make a copy to change it.",
        "request_id": refused[0].json()["error"]["request_id"],
    }
    # Ben, not shared with, still sees nothing.
    assert (await client.get(url(made), headers=as_("ben"))).status_code == 404


async def test_shared_with_the_organization_everyone_in_it_sees_it(client, as_, made):
    assert (await share(client, as_, made, org=True)).status_code == 200
    assert await titles(client, as_("ben")) == [made["title"]]
    assert await titles(client, as_("cat", org=ORG_B)) == []
    assert (await client.get(url(made), headers=as_("cat", org=ORG_B))).status_code == 404
    # Unshared again: gone for Ben.
    assert (await share(client, as_, made, org=False)).status_code == 200
    assert await titles(client, as_("ben")) == []


async def test_only_members_can_be_added_and_the_directory_can_be_closed(
    client, as_, made, platform
):
    platform.people.pop("ben")  # Ben left the organization
    gone = await share(client, as_, made, people=["ben"])
    assert gone.status_code == 422 and gone.json()["error"]["code"] == "not_a_member"
    platform.directory_error = GatewayError("member_directory_restricted", "restricted")
    closed = await share(client, as_, made, people=["bea"])
    assert closed.status_code == 403
    assert "Ask an admin" in closed.json()["error"]["message"]
    # Sharing with everyone needs no directory.
    assert (await share(client, as_, made, org=True)).status_code == 200


async def test_member_search_comes_from_datamondo_and_leaves_the_person_out(client, as_):
    found = (await client.get("/members?search=be", headers=as_("ana"))).json()["members"]
    assert sorted(m["name"] for m in found) == ["Bea", "Ben"]
    me = (await client.get("/members?search=an", headers=as_("ana"))).json()["members"]
    assert "Ana" not in [m["name"] for m in me]
    short = await client.get("/members?search=b", headers=as_("ana"))
    assert short.status_code == 422


async def test_an_admin_sees_and_deletes_any_dashboard_but_does_not_edit_it(client, as_, made):
    admin = as_("ben", role="admin")
    assert await titles(client, admin) == [made["title"]]
    seen = (await client.get(url(made), headers=admin)).json()["dashboard"]
    assert seen["access"] == {"edit": False, "delete": True, "share": False}
    ops = [{"op": "set_title", "title": "Admin's"}]
    edit = await client.post(url(made, "/ops"), json={"ops": ops, "base_version": 1},
                             headers=admin)  # fmt: skip
    assert edit.status_code == 403
    assert (await client.delete(url(made), headers=admin)).status_code == 204
    assert await titles(client, as_("ana")) == []
    # An admin of another organization sees nothing.
    assert await titles(client, as_("cat", org=ORG_B, role="admin")) == []


async def test_a_copy_is_the_persons_own_and_outlives_the_original(client, as_, made, signer):
    await share(client, as_, made, people=["bea"])
    copied = await client.post(url(made, "/copy"), headers=as_("bea"))
    assert copied.status_code == 201, copied.text
    copy = copied.json()["dashboard"]
    assert copy["title"] == made["title"] + " (copy)"
    assert copy["owner"]["name"] == "Bea" and copy["access"]["edit"] is True
    assert copy["dataset"]["id"] != made["dataset"]["id"]
    assert copy["spec"]["dataset_id"] == copy["dataset"]["id"]
    assert copy["spec"]["charts"] == made["spec"]["charts"]

    # Ana leaves DataMondo: her dashboard goes, Bea's copy and its data stay.
    assert (await _send_event(client, signer, "user.deleted", PEOPLE["ana"])).status_code == 200
    assert await titles(client, as_("bea")) == [copy["title"]]
    data = await client.get(f"/dashboards/{copy['id']}/data", headers=as_("bea"))
    assert data.status_code == 200 and data.json()["charts"]


async def test_a_copy_works_where_files_cannot_take_permissions_or_times(
    client, as_, made, monkeypatch
):
    # The deployed bucket refuses chmod and utime ("Operation not permitted"); copying the
    # contents is all a copy needs.
    import os

    def refused(*args, **kwargs):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(os, "chmod", refused)
    monkeypatch.setattr(os, "utime", refused)
    copied = await client.post(url(made, "/copy"), headers=as_("ana"))
    assert copied.status_code == 201, copied.text
    copy = copied.json()["dashboard"]
    data = await client.get(f"/dashboards/{copy['id']}/data", headers=as_("ana"))
    assert data.status_code == 200 and data.json()["charts"]


async def test_history_lists_who_changed_what_and_a_version_can_be_restored(client, as_, made):
    ops = [{"op": "set_title", "title": "Second"}]
    await client.post(url(made, "/ops"), json={"ops": ops, "base_version": 1},
                      headers=as_("ana"))  # fmt: skip
    history = (await client.get(url(made, "/versions"), headers=as_("ana"))).json()["versions"]
    assert [(v["version"], v["source"], v["title"], v["current"]) for v in history] == [
        (2, "click", "Second", True),
        (1, "rules", made["title"], False),
    ]
    assert history[0]["by"] == {"user_id": str(PEOPLE["ana"]), "name": "Ana"}

    restored = await client.post(url(made, "/restore"), json={"version": 1, "base_version": 2},
                                 headers=as_("ana"))  # fmt: skip
    assert restored.status_code == 200, restored.text
    dash = restored.json()["dashboard"]
    assert (dash["version"], dash["title"]) == (3, made["title"])
    again = await client.post(url(made, "/restore"), json={"version": 3, "base_version": 3},
                              headers=as_("ana"))  # fmt: skip
    assert again.status_code == 409

    # Shared people read the history too, but can't restore.
    await share(client, as_, made, people=["bea"])
    seen = await client.get(url(made, "/versions"), headers=as_("bea"))
    assert [v["source"] for v in seen.json()["versions"]] == ["restore", "click", "rules"]
    refused = await client.post(url(made, "/restore"), json={"version": 1, "base_version": 3},
                                headers=as_("bea"))  # fmt: skip
    assert refused.status_code == 403


async def test_a_person_who_left_shows_as_former_member(client, as_, made, signer):
    await share(client, as_, made, org=True)
    await _send_event(client, signer, "user.deleted", PEOPLE["bea"])  # someone else leaves
    seen = (await client.get(url(made), headers=as_("ben"))).json()["dashboard"]
    assert seen["owner"]["name"] == "Ana"
    copy = (await client.post(url(made, "/copy"), headers=as_("ben"))).json()["dashboard"]
    await _send_event(client, signer, "user.deleted", PEOPLE["ana"])
    history = (await client.get(f"/dashboards/{copy['id']}/versions",
                                headers=as_("ben"))).json()["versions"]  # fmt: skip
    assert history[0]["by"]["name"] == "Ben"


async def test_every_change_tells_datamondo_the_title(client, as_, made, platform):
    assert platform.items[made["id"]] == {
        "item_id": made["id"], "title": made["title"], "kind": "dashboard"
    }  # fmt: skip
    ops = [{"op": "set_title", "title": "Renamed"}]
    await client.post(url(made, "/ops"), json={"ops": ops, "base_version": 1},
                      headers=as_("ana"))  # fmt: skip
    assert platform.items[made["id"]]["title"] == "Renamed"
    await client.post(url(made, "/undo"), headers=as_("ana"))
    assert platform.items[made["id"]]["title"] == made["title"]

    # DataMondo unreachable: the change still saves.
    platform.items_error = GatewayError("gateway_unavailable", "down")
    ops = [{"op": "set_title", "title": "Offline"}]
    saved = await client.post(url(made, "/ops"), json={"ops": ops, "base_version": 1},
                              headers=as_("ana"))  # fmt: skip
    assert saved.status_code == 200 and saved.json()["dashboard"]["title"] == "Offline"


async def test_the_owners_name_is_known_once_they_open_the_list_or_share(client, as_, made, db):
    from sqlalchemy import delete

    from app.tableau_builder.models import Person

    async with db() as session, session.begin():
        await session.execute(delete(Person))  # as for a dashboard made before names were kept
    await share(client, as_, made, org=True)
    seen = (await client.get(url(made), headers=as_("bea"))).json()["dashboard"]
    assert seen["owner"]["name"] == "Ana"


async def test_the_list_carries_a_layout_sketch_and_nothing_else_of_the_spec(client, as_):
    dash = (await upload(client, as_("ana"))).json()["dashboard"]
    listed = (await client.get("/dashboards", headers=as_("ana"))).json()["dashboards"]
    item = next(d for d in listed if d["id"] == dash["id"])
    charts = dash["spec"]["charts"]
    assert item["layout"] == [{"type": c["type"], **c["position"]} for c in charts]
    assert set(item["layout"][0]) == {"type", "col", "row", "w", "h"}


async def test_an_owner_the_agent_never_heard_named_is_looked_up_in_the_directory(
    client, as_, made, db, platform
):
    from sqlalchemy import delete

    from app.tableau_builder.models import Person

    await share(client, as_, made, org=True)
    async with db() as session, session.begin():
        await session.execute(delete(Person))  # Ana's pass never carried her name
    # The directory can't answer: the name stays unknown, the list still works.
    platform.directory_error = GatewayError("directory_restricted", "closed")
    listed = (await client.get("/dashboards", headers=as_("bea"))).json()["dashboards"]
    assert [d["owner"]["name"] for d in listed if not d["mine"]] == ["Former member"]
    # The directory answers: Ana's name, kept for next time.
    platform.directory_error = None
    listed = (await client.get("/dashboards", headers=as_("bea"))).json()["dashboards"]
    assert [d["owner"]["name"] for d in listed if not d["mine"]] == ["Ana"]
