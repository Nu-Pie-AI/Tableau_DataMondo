"""Field options, calculated fields, chart explanations, the rows preview, and linking and
stacking data files (docs/spec.md sections 4.3, 4.4, 5.5, 7)."""

from __future__ import annotations

import io
import zipfile

import duckdb
import pandas as pd
import pytest

from app.tableau_builder import formula
from app.tableau_builder.tableau import validate
from tests.conftest import ORG_B
from tests.fakes import asked, tool_reply
from tests.helpers import SAMPLE_CSV

REGIONS = ["Central", "East", "South", "West"]
TARGETS = "Region,Target\n" + "".join(f"{r},{(i + 1) * 1000}\n" for i, r in enumerate(REGIONS))
COLS = {
    "Sales": {"name": "Sales", "type": "number"},
    "Cost": {"name": "Cost", "type": "number"},
    "Qty": {"name": "Qty", "type": "integer"},
    "Region": {"name": "Region", "type": "text"},
    "Day": {"name": "Day", "type": "date"},
}


def frame() -> pd.DataFrame:
    return pd.read_csv(SAMPLE_CSV)


# ---- The formula language ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "kind", "tableau"),
    [
        ("[Sales] - [Cost]", "number", "([Sales] - [Cost])"),
        ("[Qty] * 2", "integer", "([Qty] * 2)"),
        ("[Qty] / 2", "number", "([Qty] / 2)"),
        ("if [Sales] > 10 then 'big' else 'small' end", "text",
         "IF ([Sales] > 10) THEN 'big' ELSE 'small' END"),
        ("[Region] + ' area'", "text", "([Region] + ' area')"),
        ("ZN([Sales]) + IFNULL([Cost], 0)", "number", "(ZN([Sales]) + IFNULL([Cost], 0))"),
        ("DATEDIFF('day', #2025-01-01#, [Day])", "integer", "DATEDIFF('day', #2025-01-01#, [Day])"),
        ("[Sales] >= 10 AND NOT [Region] = 'East'", "boolean",
         "(([Sales] >= 10) AND (NOT ([Region] = 'East')))"),
    ],
)  # fmt: skip
def test_formulas_read_and_write_back_in_tableau_syntax(text, kind, tableau):
    compiled = formula.compile_formula(text, COLS)
    assert compiled.type == kind
    assert compiled.tableau == tableau
    # Written again, it reads the same.
    assert formula.compile_formula(compiled.tableau, COLS).tableau == tableau


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("SUM([Sales])", "row by row"),
        ("[Nope] + 1", "isn't a column"),
        ("[Region] + 1", "joins two texts"),
        ("Sales - Cost", "brackets"),
        ("[Sales] -", "ends too soon"),
        ("IF [Sales] THEN 1 END", "IF needs true/false"),
        ("1 + 2", "at least one field"),
        ("ROUND([Sales], [Qty])", "whole number of digits"),
        ("DATEDIFF('hour', [Day], [Day])", "'day', 'month' or 'year'"),
        ("IF [Sales] > 1 THEN 'a' ELSE 2 END", "mix text and numbers"),
        ("SQRT([Sales])", "isn't available"),
    ],
)
def test_formulas_that_dont_fit_say_why(text, says):
    with pytest.raises(formula.FormulaError, match=says):
        formula.compile_formula(text, COLS)


def test_a_formula_means_the_same_in_duckdb_as_in_tableau():
    rows = duckdb.sql(  # noqa: F841 (read by name in the queries below)
        "SELECT * FROM (VALUES (10.0, 4.0, 3, 'East'), (5.0, NULL, 0, NULL)) t(Sales, Cost, Qty, "
        "Region)"
    )
    cases = {
        "[Sales] / [Qty]": [10 / 3, None],  # dividing by zero gives NULL, as in Tableau
        "[Sales] - [Cost]": [6.0, None],  # NULL in, NULL out
        "ZN([Cost])": [4.0, 0.0],
        "[Region] + '!'": ["East!", None],
        "IF [Qty] > 1 THEN 'many' END": ["many", None],  # no ELSE: NULL
        "ROUND([Sales] / [Qty], 1)": [3.3, None],
    }
    for text, expected in cases.items():
        sql = formula.compile_formula(text, COLS).sql
        got = [r[0] for r in duckdb.sql(f"SELECT {sql} FROM rows").fetchall()]
        got = [float(v) if v is not None and not isinstance(v, str) else v for v in got]
        for value, want in zip(got, expected, strict=True):
            assert (value is None) if want is None else value == pytest.approx(want), text


# ---- Through the routes -----------------------------------------------------------------------


@pytest.fixture
async def made(client, as_, platform):
    platform.models = []  # no AI: the rule-based dashboard
    files = {"file": ("orders.csv", SAMPLE_CSV.read_bytes(), "text/csv")}
    response = await client.post("/datasets", files=files, headers=as_("ana"))
    assert response.status_code == 201, response.text
    return response.json()["dashboard"]


async def edit(client, headers, dash, operations):
    return await client.post(f"/dashboards/{dash['id']}/ops",
                             json={"ops": operations, "base_version": dash["version"]},
                             headers=headers)  # fmt: skip


def column(dash, name, key="s1"):
    source = next(s for s in dash["sources"] if s["key"] == key)
    return next((c for c in source["profile"]["columns"] if c["name"] == name), None)


async def test_a_calculated_field_works_in_charts_and_in_the_workbook(client, as_, made):
    calc = {"op": "add_calc", "name": "Margin", "formula": "[Profit] / [Sales]",
            "column": {"type": "text", "role": "dimension"}}  # fmt: skip
    chart = {"op": "add_chart", "chart": {"title": "Profit by region", "type": "bar",
                                          "x": {"field": "Region"},
                                          "y": {"field": "Net", "agg": "sum"}}}  # fmt: skip
    net = {"op": "add_calc", "name": "Net", "formula": "[Sales] - [Profit]"}
    response = await edit(client, as_("ana"), made, [calc, net, chart])
    assert response.status_code == 200, response.text
    dash = response.json()["dashboard"]
    margin = column(dash, "Margin")
    # The server worked out its values; what the request sent in "column" was ignored.
    assert margin["type"] == "number" and margin["role"] == "measure"
    assert margin["formula"] == "([Profit] / [Sales])" and "sql" not in margin

    data = (await client.get(f"/dashboards/{dash['id']}/data", headers=as_("ana"))).json()
    bars = data["charts"][dash["spec"]["charts"][-1]["id"]]["rows"]
    df = frame()
    expected = (df["Sales"] - df["Profit"]).groupby(df["Region"]).sum()
    assert {r["x"]: r["y"] for r in bars} == pytest.approx(expected.to_dict())

    twbx = await client.post(f"/dashboards/{dash['id']}/export", headers=as_("ana"))
    assert twbx.status_code == 200, twbx.text
    with zipfile.ZipFile(io.BytesIO(twbx.content)) as z:
        xml = z.read(next(n for n in z.namelist() if n.endswith(".twb")))
    assert validate.problems(xml) == []
    assert b'formula="([Sales] - [Profit])"' in xml and b'caption="Net"' in xml


async def test_a_formula_that_doesnt_fit_is_refused_in_words(client, as_, made):
    bad = [{"op": "add_calc", "name": "Bad", "formula": "SUM([Sales])"}]
    response = await edit(client, as_("ana"), made, bad)
    assert response.status_code == 422
    assert "row by row" in response.json()["error"]["message"]
    taken = [{"op": "add_calc", "name": "Sales", "formula": "[Sales] * 2"}]
    assert (await edit(client, as_("ana"), made, taken)).status_code == 422


async def test_field_options_show_in_the_data_pane_and_the_workbook(client, as_, made):
    options = [
        {"op": "set_field_options", "field": "Sales", "label": "Revenue", "format": "decimal",
         "agg": "avg"},
        {"op": "set_field_options", "field": "Quantity", "role": "dimension"},
        {"op": "set_field_options", "field": "Order ID", "hidden": True},
    ]  # fmt: skip
    response = await edit(client, as_("ana"), made, options)
    assert response.status_code == 200, response.text
    dash = response.json()["dashboard"]
    sales = column(dash, "Sales")
    assert (sales["label"], sales["format"], sales["default_agg"]) == ("Revenue", "decimal", "avg")
    assert column(dash, "Quantity")["role"] == "dimension"
    assert column(dash, "Order ID")["hidden"] is True
    twbx = await client.post(f"/dashboards/{dash['id']}/export", headers=as_("ana"))
    with zipfile.ZipFile(io.BytesIO(twbx.content)) as z:
        xml = z.read(next(n for n in z.namelist() if n.endswith(".twb")))
    assert validate.problems(xml) == []
    assert b'caption="Revenue"' in xml and b'hidden="true"' in xml
    # Clearing puts it back; undo brings the settings back too.
    cleared = await edit(client, as_("ana"), dash,
                         [{"op": "set_field_options", "field": "Sales", "label": "",
                           "format": "auto", "agg": "auto"}])  # fmt: skip
    assert "label" not in column(cleared.json()["dashboard"], "Sales")


async def test_only_numbers_switch_role_or_take_a_format(client, as_, made):
    for op in ({"role": "measure"}, {"format": "percent"}):
        response = await edit(client, as_("ana"), made,
                              [{"op": "set_field_options", "field": "Region", **op}])  # fmt: skip
        assert response.status_code == 422


async def test_the_ai_writes_a_formula_from_plain_words(client, as_, made, platform):
    from datamondo_agent_kit import ModelInfo

    platform.models = [ModelInfo(id="test/model-a")]
    answers = iter([
        tool_reply("submit_formula", {"name": "Net", "formula": "SUM([Sales])"}),  # repaired
        tool_reply("submit_formula", {"name": "Net", "formula": "[Sales] - [Profit]"}),
    ])  # fmt: skip
    platform.answer = lambda request: next(answers)
    response = await client.post(
        f"/dashboards/{made['id']}/calcs/from-words",
        json={"message": "sales minus profit", "base_version": made["version"]},
        headers=as_("ana"),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["name"] == "Net" and body["formula"] == "([Sales] - [Profit])"
    assert column(body["dashboard"], "Net")["type"] == "number"
    assert body["usage"]["calls"] == 2
    assert [c["name"] for c in asked(platform.requests[0])["columns"]][:2] == ["Order ID",
                                                                               "Order Date"]


async def test_without_ai_the_formula_is_written_by_hand(client, as_, made):
    response = await client.post(
        f"/dashboards/{made['id']}/calcs/from-words",
        json={"message": "sales minus profit", "base_version": made["version"]},
        headers=as_("ana"),
    )
    assert response.status_code == 200
    assert response.json()["dashboard"] is None
    assert "Write the formula yourself" in response.json()["message"]


async def test_explain_names_real_points_and_only_the_charts_numbers(client, as_, made, platform):
    from datamondo_agent_kit import ModelInfo

    platform.models = [ModelInfo(id="test/model-a")]
    chart = {"op": "add_chart", "chart": {"title": "Sales by region", "type": "bar",
                                          "x": {"field": "Region"},
                                          "y": {"field": "Quantity", "agg": "count"}}}  # fmt: skip
    dash = (await edit(client, as_("ana"), made, [chart])).json()["dashboard"]
    chart_id = dash["spec"]["charts"][-1]["id"]
    counts = frame()["Region"].value_counts()
    top = counts.idxmax()
    answers = iter([
        tool_reply("submit_explanation", {"summary": "Mars leads with 99999 orders.",
                                          "unusual": [{"point": "Mars", "why": "Odd."}]}),
        tool_reply("submit_explanation", {"summary": f"{top} has the most orders.",
                                          "unusual": [{"point": top, "why": "It leads."}]}),
    ])  # fmt: skip
    platform.answer = lambda request: next(answers)
    response = await client.post(f"/dashboards/{dash['id']}/charts/{chart_id}/explain",
                                 json={}, headers=as_("ana"))  # fmt: skip
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"] == f"{top} has the most orders."
    assert body["unusual"] == [{"x": top, "color": None, "why": "It leads."}]
    repair = platform.requests[1].messages[-1].content or ""
    assert "99999" in str(platform.requests[1].messages) or "not one of the listed" in repair


async def test_the_rows_preview_pages_and_searches(client, as_, made):
    url = f"/dashboards/{made['id']}/files/s1/rows"
    page = (await client.get(url, params={"limit": 5}, headers=as_("ana"))).json()
    assert page["total"] == len(frame()) and len(page["rows"]) == 5
    assert page["columns"][0] == "Order ID"
    found = (await client.get(url, params={"search": "texas"}, headers=as_("ana"))).json()
    assert found["total"] == int((frame()["State"] == "Texas").sum())
    other = await client.get(url, headers=as_("ana", org=ORG_B))
    assert other.status_code == 404


async def add_targets(client, as_, dash):
    files = {"file": ("targets.csv", TARGETS.encode(), "text/csv")}
    response = await client.post(f"/dashboards/{dash['id']}/files", files=files,
                                 data={"base_version": str(dash["version"])},
                                 headers=as_("ana"))  # fmt: skip
    assert response.status_code == 200, response.text
    return response.json()["dashboard"]


async def test_linking_adds_the_other_files_columns_to_every_row(client, as_, made):
    dash = await add_targets(client, as_, made)
    response = await client.post(f"/dashboards/{dash['id']}/files/link",
                                 json={"main": "s1", "other": "s2", "on": [["Region", "Region"]]},
                                 headers=as_("ana"))  # fmt: skip
    assert response.status_code == 201, response.text
    body = response.json()
    linked = next(s for s in body["dashboard"]["sources"] if s["key"] == body["key"])
    assert linked["row_count"] == len(frame())
    names = [c["name"] for c in linked["profile"]["columns"]]
    assert "Target" in names and names.count("Region") == 1
    kpi = {"op": "add_chart", "chart": {"source": body["key"], "title": "Target", "type": "kpi",
                                        "y": {"field": "Target", "agg": "sum"}}}  # fmt: skip
    dash = (await edit(client, as_("ana"), body["dashboard"], [kpi])).json()["dashboard"]
    data = (await client.get(f"/dashboards/{dash['id']}/data", headers=as_("ana"))).json()
    per_region = {r: (i + 1) * 1000 for i, r in enumerate(REGIONS)}
    expected = int(frame()["Region"].map(per_region).sum())
    assert data["charts"][dash["spec"]["charts"][-1]["id"]]["rows"] == [{"y": expected}]


async def test_linking_refuses_keys_that_would_count_rows_twice(client, as_, made):
    dash = await add_targets(client, as_, made)
    response = await client.post(f"/dashboards/{dash['id']}/files/link",
                                 json={"main": "s2", "other": "s1", "on": [["Region", "Region"]]},
                                 headers=as_("ana"))  # fmt: skip
    assert response.status_code == 422
    assert "count rows twice" in response.json()["error"]["message"]


async def test_stacking_puts_rows_one_after_the_other(client, as_, made):
    dash = await add_targets(client, as_, made)
    files = {"file": ("more.csv", TARGETS.encode(), "text/csv")}
    response = await client.post(f"/dashboards/{dash['id']}/files", files=files,
                                 data={"base_version": str(dash["version"])},
                                 headers=as_("ana"))  # fmt: skip
    dash = response.json()["dashboard"]
    response = await client.post(f"/dashboards/{dash['id']}/files/stack",
                                 json={"keys": ["s2", "s3"]}, headers=as_("ana"))  # fmt: skip
    assert response.status_code == 201, response.text
    body = response.json()
    stacked = next(s for s in body["dashboard"]["sources"] if s["key"] == body["key"])
    assert stacked["row_count"] == 8
    file_col = next(c for c in stacked["profile"]["columns"] if c["name"] == "File")
    assert {v["value"] for v in file_col["top_values"]} == {"targets.csv", "more.csv"}
    clash = await client.post(f"/dashboards/{dash['id']}/files/stack",
                              json={"keys": ["s1", "s2"]}, headers=as_("ana"))  # fmt: skip
    assert clash.status_code == 201  # different columns stack too; the gaps stay empty
