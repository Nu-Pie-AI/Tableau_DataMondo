"""Id columns in files added later, and "Treat as an ID" (docs/spec.md sections 5.5 and 7)."""

from __future__ import annotations

import pytest

from app.tableau_builder import fields, ops
from app.tableau_builder.spec import Spec
from tests.fakes import asked, default_answer, tool_reply
from tests.helpers import SAMPLE_CSV

# A sales file where EmployeeKey repeats (so the profile alone can't tell it is an id).
STAFF = "EmployeeKey,Title,Units\n" + "".join(
    f"{k},{t},{u}\n"
    for k, t, u in [(272, "Sales Rep", 5), (272, "Sales Rep", 7), (281, "Director", 2),
                    (281, "Director", 9), (290, "Sales Rep", 4), (290, "Sales Rep", 1)]
)  # fmt: skip


async def upload(client, headers, data: bytes, name: str):
    files = {"file": (name, data, "text/csv")}
    return await client.post("/datasets", files=files, headers=headers)


async def add(client, headers, dash: dict, data: bytes = STAFF.encode(), name="staff.csv"):
    files = {"file": (name, data, "text/csv")}
    form = {"base_version": str(dash["version"])}
    return await client.post(f"/dashboards/{dash['id']}/files", files=files, data=form,
                             headers=headers)  # fmt: skip


def kinds_answer(codes: list[str]):
    def answer(request):
        if request.tools[0].name != "submit_columns":
            return default_answer(request)
        asked_about = [c["name"] for c in asked(request)["columns"]]
        amounts = [n for n in asked_about if n not in codes]
        return tool_reply("submit_columns", {"codes": codes, "amounts": amounts},
                          model=request.model)  # fmt: skip

    return answer


def column(dash: dict, key: str, name: str) -> dict:
    source = next(s for s in dash["sources"] if s["key"] == key)
    return next(c for c in source["profile"]["columns"] if c["name"] == name)


@pytest.fixture
async def made(client, as_, platform):
    response = await upload(client, as_("ana"), SAMPLE_CSV.read_bytes(), "orders.csv")
    assert response.status_code == 201, response.text
    return response.json()["dashboard"]


async def test_an_added_file_has_its_ids_judged_and_never_added_up(client, as_, platform, made):
    platform.answer = kinds_answer(["EmployeeKey"])
    response = await add(client, as_("ana"), made)
    assert response.status_code == 200, response.text
    assert "notice" not in response.json()
    dash = response.json()["dashboard"]
    key = column(dash, "s2", "EmployeeKey")
    assert key["code"] is True and key["role"] == "dimension"
    assert column(dash, "s2", "Units").get("amount") is True
    for chart in dash["spec"]["charts"]:
        if chart["source"] == "s2" and chart["y"]["field"] == "EmployeeKey":
            assert chart["y"]["agg"] in ("count", "countd")
    asks = [r for r in platform.requests if r.tools[0].name == "submit_columns"]
    assert len(asks) == 1
    assert [c["name"] for c in asked(asks[0])["columns"]] == ["EmployeeKey", "Units"]


async def test_every_whole_number_column_must_be_judged(client, as_, platform, made):
    answers = iter([
        tool_reply("submit_columns", {"codes": ["EmployeeKey"], "amounts": []}),
        tool_reply("submit_columns", {"codes": ["EmployeeKey"], "amounts": ["Units"]}),
    ])  # fmt: skip
    platform.answer = lambda r: next(answers) if r.tools[0].name == "submit_columns" else None
    dash = (await add(client, as_("ana"), made)).json()["dashboard"]
    assert column(dash, "s2", "EmployeeKey")["code"] is True
    repair = platform.requests[-1]
    assert "not yet judged: 'Units'" in str(repair.messages)


async def test_without_ai_the_file_is_added_and_says_ids_were_not_checked(client, as_, platform,
                                                                          made):  # fmt: skip
    platform.models = []
    response = await add(client, as_("ana"), made)
    assert response.status_code == 200
    assert (
        "couldn't check which whole-number fields of staff.csv are ids"
        in (response.json()["notice"])
    )
    assert not column(response.json()["dashboard"], "s2", "EmployeeKey").get("code")


async def test_a_file_with_nothing_to_judge_costs_nothing(client, as_, platform, made):
    before = len(platform.requests)
    text = "Region,Goal\nEast,1.5\nWest,2.5\n"
    response = await add(client, as_("ana"), made, text.encode(), "goals.csv")
    assert response.status_code == 200 and "notice" not in response.json()
    assert len(platform.requests) == before


async def test_a_linked_file_keeps_what_was_judged(client, as_, platform, made):
    platform.answer = kinds_answer(["EmployeeKey"])
    dash = (await add(client, as_("ana"), made)).json()["dashboard"]
    before = len(platform.requests)
    linked = await client.post(f"/dashboards/{dash['id']}/files/link",
                               json={"main": "s2", "other": "s2", "on": [["Title", "Title"]]},
                               headers=as_("ana"))  # fmt: skip
    assert linked.status_code == 422  # two different files
    stacked = await client.post(f"/dashboards/{dash['id']}/files/stack",
                                json={"keys": ["s1", "s2"]}, headers=as_("ana"))  # fmt: skip
    assert stacked.status_code == 201, stacked.text
    body = stacked.json()
    assert column(body["dashboard"], body["key"], "EmployeeKey")["code"] is True
    # Every whole-number column was already judged in the files it came from.
    assert len(platform.requests) == before


async def test_treat_as_an_id_counts_instead_of_adding_up(client, as_, platform, made):
    platform.models = []
    dash = (await add(client, as_("ana"), made)).json()["dashboard"]
    chart = {"source": "s2", "title": "Keys by title", "type": "bar", "x": {"field": "Title"},
             "y": {"field": "EmployeeKey", "agg": "sum"}}  # fmt: skip
    url = f"/dashboards/{dash['id']}/ops"
    dash = (await client.post(url, json={"ops": [{"op": "add_chart", "chart": chart}],
                                         "base_version": dash["version"]},
                              headers=as_("ana"))).json()["dashboard"]  # fmt: skip
    op = {"op": "set_field_options", "source": "s2", "field": "EmployeeKey", "kind": "id"}
    response = await client.post(url, json={"ops": [op], "base_version": dash["version"]},
                                 headers=as_("ana"))  # fmt: skip
    assert response.status_code == 200, response.text
    dash = response.json()["dashboard"]
    keys = [c for c in dash["spec"]["charts"] if c["title"] == "Keys by title"][0]
    assert keys["y"] == {"field": "EmployeeKey", "agg": "countd"}
    assert {"source": "s2", "field": "EmployeeKey", "kind": "id"}.items() <= next(
        f for f in dash["spec"]["fields"] if f["field"] == "EmployeeKey"
    ).items()
    data = (await client.get(f"/dashboards/{dash['id']}/data", headers=as_("ana"))).json()
    assert sorted(r["y"] for r in data["charts"][keys["id"]]["rows"]) == [1, 2]
    text = {"op": "set_field_options", "source": "s2", "field": "Title", "kind": "id"}
    refused = await client.post(url, json={"ops": [text], "base_version": dash["version"]},
                                headers=as_("ana"))  # fmt: skip
    assert refused.status_code == 422


def test_treat_as_a_number_undoes_the_ais_id():
    profile = {"row_count": 3, "columns": [
        {"name": "Code", "type": "integer", "role": "dimension", "code": True, "nulls": 0,
         "distinct": 3, "min": 1, "max": 3, "top_values": None, "geo": None}]}  # fmt: skip
    spec = Spec.model_validate({"title": "T", "dataset_id": "d", "charts": [
        {"id": "c1", "title": "Codes", "type": "kpi", "y": {"field": "Code", "agg": "countd"},
         "position": {"col": 0, "row": 0, "w": 3, "h": 2}}]})  # fmt: skip
    new, problems = ops.apply(spec, [ops.SetFieldOptions(op="set_field_options", field="Code",
                                                         kind="amount")], profile)  # fmt: skip
    assert problems == []
    col = fields.effective(new, profile)["s1"]["columns"][0]
    assert col["role"] == "measure" and "code" not in col and col["amount"] is True


async def test_a_cleaned_file_keeps_what_was_judged(client, as_, platform, made):
    """Where Track 1 (cleaning) meets the id judging: ids and amounts survive a clean."""
    platform.answer = kinds_answer(["EmployeeKey"])
    repeated = (STAFF + "290,Sales Rep,1\n").encode()  # one repeated row to remove
    dash = (await add(client, as_("ana"), made, repeated)).json()["dashboard"]
    before = len(platform.requests)
    cleaned = await client.post(f"/dashboards/{dash['id']}/files/s2/clean",
                                json={"actions": [{"action": "dedupe"}],
                                      "base_version": dash["version"]},
                                headers=as_("ana"))  # fmt: skip
    assert cleaned.status_code == 201, cleaned.text
    body = cleaned.json()
    assert column(body["dashboard"], body["key"], "EmployeeKey")["code"] is True
    assert column(body["dashboard"], body["key"], "Units").get("amount") is True
    assert len(platform.requests) == before  # nothing asked again
