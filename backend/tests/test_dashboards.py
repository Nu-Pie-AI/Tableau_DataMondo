"""Upload, dashboards, click edits, undo and redo through the API (docs/spec.md section 4)."""

from __future__ import annotations

import asyncio

import pytest

from tests.conftest import ORG_B
from tests.helpers import SAMPLE_CSV, excel_bytes, sample_frame


async def upload(client, headers, data=None, name="orders.csv", sheet=None):
    files = {"file": (name, data if data is not None else SAMPLE_CSV.read_bytes(), "text/csv")}
    form = {"sheet": sheet} if sheet else None
    return await client.post("/datasets", files=files, data=form, headers=headers)


@pytest.fixture
async def made(client, as_, platform):
    platform.models = []  # no AI: the rule-based dashboard, which these tests know
    response = await upload(client, as_("ana"))
    assert response.status_code == 201, response.text
    return response.json()["dashboard"]


async def test_upload_builds_a_dashboard_in_one_step(client, as_, made):
    assert made["version"] == 1 and made["can_undo"] is False
    assert made["dataset"]["row_count"] == 600
    assert len(made["spec"]["charts"]) == 6
    listed = (await client.get("/dashboards", headers=as_("ana"))).json()["dashboards"]
    assert [d["id"] for d in listed] == [made["id"]]
    assert listed[0]["file_name"] == "orders.csv"


async def test_chart_data_comes_from_the_file(client, as_, made):
    body = (await client.get(f"/dashboards/{made['id']}/data", headers=as_("ana"))).json()
    assert body["version"] == 1
    assert body["charts"]["c1"]["rows"][0]["y"] == pytest.approx(sample_frame()["Sales"].sum())


async def test_click_edit_undo_and_redo(client, as_, made):
    url = f"/dashboards/{made['id']}"
    ops = [{"op": "set_chart_type", "chart_id": "c5", "type": "bar"}]
    edited = await client.post(f"{url}/ops", json={"ops": ops, "base_version": 1},
                               headers=as_("ana"))  # fmt: skip
    assert edited.status_code == 200, edited.text
    dash = edited.json()["dashboard"]
    assert dash["version"] == 2 and dash["can_undo"] is True
    assert dash["spec"]["charts"][4]["type"] == "bar"

    stale = await client.post(f"{url}/ops", json={"ops": ops, "base_version": 1},
                              headers=as_("ana"))  # fmt: skip
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "version_conflict"

    undone = (await client.post(f"{url}/undo", headers=as_("ana"))).json()["dashboard"]
    assert undone["version"] == 1 and undone["can_redo"] is True
    assert undone["spec"]["charts"][4]["type"] == "bar_horizontal"
    redone = (await client.post(f"{url}/redo", headers=as_("ana"))).json()["dashboard"]
    assert redone["version"] == 2
    again = await client.post(f"{url}/redo", headers=as_("ana"))
    assert again.status_code == 409 and again.json()["error"]["code"] == "nothing_to_redo"

    # A new edit after an undo drops the undone version.
    await client.post(f"{url}/undo", headers=as_("ana"))
    title = [{"op": "set_title", "chart_id": None, "title": "Orders"}]
    dash = (await client.post(f"{url}/ops", json={"ops": title, "base_version": 1},
                              headers=as_("ana"))).json()["dashboard"]  # fmt: skip
    assert dash["version"] == 2 and dash["latest_version"] == 2 and dash["title"] == "Orders"


async def test_two_edits_at_once_save_one_version(client, as_, made):
    url = f"/dashboards/{made['id']}/ops"
    bodies = [
        {"ops": [{"op": "set_title", "chart_id": None, "title": t}], "base_version": 1}
        for t in ("First", "Second")
    ]
    answers = await asyncio.gather(*(client.post(url, json=b, headers=as_("ana")) for b in bodies))
    assert sorted(a.status_code for a in answers) == [200, 409]
    dash = (await client.get(f"/dashboards/{made['id']}", headers=as_("ana"))).json()["dashboard"]
    assert dash["version"] == 2 and dash["latest_version"] == 2


async def test_invalid_click_edit_is_explained(client, as_, made):
    ops = [{"op": "set_field", "chart_id": "c5", "axis": "y", "field": "Nope", "agg": "sum"}]
    body = {"ops": ops, "base_version": 1}
    response = await client.post(f"/dashboards/{made['id']}/ops", json=body, headers=as_("ana"))
    assert response.status_code == 422
    assert "'Nope' is not a column" in response.json()["error"]["message"]


async def test_dashboards_are_private(client, as_, made):
    for headers in (as_("bea"), as_("cat", org=ORG_B)):
        response = await client.get(f"/dashboards/{made['id']}", headers=headers)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "dashboard_not_found"
        data = await client.get(f"/dashboards/{made['id']}/data", headers=headers)
        assert data.status_code == 404
        assert (await client.get("/dashboards", headers=headers)).json()["dashboards"] == []


async def test_delete_removes_dashboard_and_files(client, as_, made):
    storage = client.app.state.storage
    folder = storage.root / "org"
    response = await client.delete(f"/dashboards/{made['id']}", headers=as_("ana"))
    assert response.status_code == 204
    assert (await client.get(f"/dashboards/{made['id']}", headers=as_("ana"))).status_code == 404
    datasets = list((storage.root / "org").rglob("data.parquet"))
    assert datasets == []
    assert folder.exists()


async def test_upload_errors(client, as_):
    bad = await upload(client, as_("ana"), b"x", name="notes.pdf")
    assert bad.status_code == 415 and bad.json()["error"]["code"] == "file_type"
    empty = await upload(client, as_("ana"), b"a,b\n")
    assert empty.status_code == 422 and empty.json()["error"]["code"] == "file_empty"
    client.app.state.settings.max_upload_bytes = 1024
    big = await upload(client, as_("ana"))
    assert big.status_code == 413 and big.json()["error"]["code"] == "file_too_large"
    assert list((client.app.state.storage.root).rglob("*.parquet")) == []


async def test_excel_sheet_choice(client, as_):
    data = excel_bytes({"One": [["A", "B"], ["x", 1]], "Two": [["C", "D"], ["y", 2], ["z", 3]]})
    first = (await upload(client, as_("ana"), data, name="book.xlsx")).json()["dataset"]
    assert first["sheet"] == "One" and first["sheets"] == ["One", "Two"]
    second = (await upload(client, as_("ana"), data, name="book.xlsx", sheet="Two")).json()
    assert second["dataset"]["sheet"] == "Two" and second["dataset"]["row_count"] == 2
