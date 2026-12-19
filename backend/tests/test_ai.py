"""The AI steps (docs/spec.md section 7): first dashboard and chat edits, checked by code."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from app.core.models import AiUsage
from app.tableau_builder import service
from app.tableau_builder.models import DashboardVersion
from tests.fakes import asked, good_dashboard, tool_reply
from tests.helpers import SAMPLE_CSV


async def upload(client, headers):
    files = {"file": ("orders.csv", SAMPLE_CSV.read_bytes(), "text/csv")}
    response = await client.post("/datasets", files=files, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["dashboard"]


async def sources(db):
    async with db() as session:
        return (await session.scalars(select(DashboardVersion.source))).all()


async def test_the_ai_designs_the_first_dashboard(client, as_, platform, db):
    dash = await upload(client, as_("ana"))
    assert dash["title"] == "AI dashboard"
    assert [c["type"] for c in dash["spec"]["charts"]] == ["kpi", "bar", "bar"]
    assert await sources(db) == ["ai_create"]
    sent = asked(platform.requests[0])
    assert sent["file"] == "orders.csv"
    assert {c["name"] for c in sent["profile"]["columns"]} >= {"Sales", "Region"}
    # The profile goes to the model, never the rows: no single sale amount is in the text.
    assert "1895.99" not in platform.requests[0].messages[1].content
    async with db() as session:
        usage = (await session.scalars(select(AiUsage))).all()
        assert [(u.step, u.ok) for u in usage] == [("dashboard_create", True)]


async def test_a_wrong_field_goes_back_for_repair(client, as_, platform):
    answers = iter([
        tool_reply("submit_dashboard", {"title": "Oops", "amounts": ["Quantity"], "charts": [
            {"title": "A", "type": "kpi", "y": {"field": "Revenue", "agg": "sum"}},
            {"title": "B", "type": "kpi", "y": {"field": "Sales", "agg": "sum"}},
            {"title": "C", "type": "kpi", "y": {"field": "Profit", "agg": "sum"}},
        ]}),
    ])  # fmt: skip
    platform.answer = lambda request: next(answers, None) or good_dashboard(request)
    dash = await upload(client, as_("ana"))
    assert dash["title"] == "AI dashboard"
    assert len(platform.requests) == 2
    feedback = platform.requests[1].messages[-1].content
    assert "'Revenue' is not a column of the data" in feedback


def coded_dashboard(codes, kpi_agg="countd"):
    return lambda request: tool_reply("submit_dashboard", {"title": "Coded", "codes": codes,
        "charts": [
            {"title": "Sales", "type": "kpi", "y": {"field": "Sales", "agg": "sum"}},
            {"title": "Quantities", "type": "kpi", "y": {"field": "Quantity", "agg": kpi_agg}},
            {"title": "By quantity", "type": "bar", "x": {"field": "Quantity"},
             "y": {"field": "Sales", "agg": "sum"}},
        ]})  # fmt: skip


async def test_the_ai_marks_number_columns_that_are_codes_and_they_are_never_added_up(
    client, as_, platform
):
    # Which numbers are codes (ids, keys) is the model's call; here it says Quantity is one.
    platform.answer = coded_dashboard(["Quantity"])
    dash = await upload(client, as_("ana"))
    assert dash["title"] == "Coded"
    got = await client.get(f"/dashboards/{dash['id']}", headers=as_("ana"))
    column = next(c for c in got.json()["dashboard"]["dataset"]["profile"]["columns"]
                  if c["name"] == "Quantity")  # fmt: skip
    assert column["role"] == "dimension" and column["code"] is True

    # Later edits see it as a code: averaging it goes back for repair.
    platform.requests.clear()
    answers = iter([
        edit_answer("Done.", [{"op": "add_chart", "chart": {
            "title": "Avg", "type": "kpi", "y": {"field": "Quantity", "agg": "avg"}}}]),
        edit_answer("Counted them instead.", [{"op": "add_chart", "chart": {
            "title": "Kinds", "type": "kpi", "y": {"field": "Quantity", "agg": "countd"}}}]),
    ])  # fmt: skip
    platform.answer = lambda request: next(answers)(request)
    edited = await chat(client, as_("ana"), dash, "Add the average quantity")
    assert edited.status_code == 200, edited.text
    sent = {c["name"]: c for c in asked(platform.requests[0])["profile"]["columns"]}
    assert sent["Quantity"]["code"] is True and sent["Quantity"]["role"] == "dimension"
    feedback = platform.requests[1].messages[-1].content
    assert "'Quantity' holds codes, not amounts; use count or countd for it" in feedback


async def test_codes_must_be_number_columns_of_the_data_and_charts_must_respect_them(
    client, as_, platform
):
    answers = iter(
        [
            coded_dashboard(["Region", "Nope"]),
            coded_dashboard(["Quantity"], kpi_agg="avg"),
            coded_dashboard(["Quantity"]),
        ]
    )
    platform.answer = lambda request: next(answers)(request)
    dash = await upload(client, as_("ana"))
    assert dash["title"] == "Coded"
    assert len(platform.requests) == 3  # the answer and two repairs
    said = [m.content for m in platform.requests[-1].messages if isinstance(m.content, str)]
    first, second = said[-2], said[-1]
    assert "codes: there is no column 'Nope'" in first
    assert "codes: 'Region' is text, not a number column; leave it out" in first
    assert "'Quantity' holds codes, not amounts" in second


async def test_without_ai_the_rules_build_it(client, as_, platform, db):
    platform.answer = lambda request: tool_reply("submit_dashboard", {"title": "", "charts": []})
    dash = await upload(client, as_("ana"))
    assert dash["title"] == "orders overview"
    assert len(platform.requests) == 3  # the answer and two repairs
    platform.requests.clear()
    platform.models = []
    await upload(client, as_("ana"))
    assert platform.requests == []
    assert await sources(db) == ["rules", "rules"]


def edit_answer(reply, ops):
    return lambda request: tool_reply("submit_edit", {"reply": reply, "ops": ops})


async def chat(client, headers, dash, message, version=1, chart_id=None):
    body = {"message": message, "base_version": version, "chart_id": chart_id}
    return await client.post(f"/dashboards/{dash['id']}/chat", json=body, headers=headers)


async def test_chat_changes_the_dashboard(client, as_, platform):
    dash = await upload(client, as_("ana"))
    platform.answer = edit_answer("Made it a line chart.", [
        {"op": "set_chart_type", "chart_id": "c2", "type": "line", "field": None},
        {"op": "set_title", "chart_id": "c2", "title": "Sales by region"},
    ])  # fmt: skip
    response = await chat(client, as_("ana"), dash, "make the region chart a line", chart_id="c2")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["changed"] is True and body["reply"] == "Made it a line chart."
    chart = body["dashboard"]["spec"]["charts"][1]
    assert chart["type"] == "line" and chart["title"] == "Sales by region"
    assert body["dashboard"]["version"] == 2
    sent = asked(platform.requests[-1])
    assert sent["selected_chart"] == "c2" and sent["message"] == "make the region chart a line"
    history = (await client.get(f"/dashboards/{dash['id']}/chat", headers=as_("ana"))).json()
    assert [(m["role"], m["text"]) for m in history["messages"]] == [
        ("person", "make the region chart a line"), ("agent", "Made it a line chart."),
    ]  # fmt: skip


async def test_chat_can_ask_back(client, as_, platform):
    dash = await upload(client, as_("ana"))
    response = await chat(client, as_("ana"), dash, "make the big one red")
    body = response.json()
    assert body["changed"] is False and body["reply"] == "Which chart do you mean?"
    assert body["dashboard"]["version"] == 1


async def test_chat_that_cannot_be_done_changes_nothing(client, as_, platform):
    dash = await upload(client, as_("ana"))
    platform.answer = edit_answer("Done.", [{"op": "remove_chart", "chart_id": "c42"}])
    body = (await chat(client, as_("ana"), dash, "remove the forecast")).json()
    assert body == {**body, "changed": False, "reply": service.CHAT_FAILED}
    assert len(platform.requests) == 1 + 3
    platform.models = []
    body = (await chat(client, as_("ana"), dash, "remove the forecast")).json()
    assert body["reply"] == service.CHAT_UNAVAILABLE


async def test_chat_limits_and_conflicts(client, as_):
    dash = await upload(client, as_("ana"))
    long = await chat(client, as_("ana"), dash, "x" * 1001)
    assert long.status_code == 422 and long.json()["error"]["code"] == "message_length"
    stale = await chat(client, as_("ana"), dash, "hello", version=5)
    assert stale.status_code == 409
    other = await chat(client, as_("bea"), dash, "hello")
    assert other.status_code == 404


async def test_each_ai_action_says_what_it_used_and_the_dashboard_adds_it_up(client, as_, platform):
    # The fake gateway answers every call with 100 tokens in and 20 out.
    files = {"file": ("orders.csv", SAMPLE_CSV.read_bytes(), "text/csv")}
    made = await client.post("/datasets", files=files, headers=as_("ana"))
    assert made.json()["usage"] == {
        "calls": 1, "input_tokens": 100, "output_tokens": 20, "models": [platform.models[0].id],
    }  # fmt: skip
    dash = made.json()["dashboard"]
    answers = iter([
        edit_answer("Done.", [{"op": "remove_chart", "chart_id": "nope"}]),  # repaired once
        edit_answer("Removed it.", [{"op": "remove_chart", "chart_id": "c3"}]),
    ])  # fmt: skip
    platform.answer = lambda request: next(answers)(request)
    edited = (await chat(client, as_("ana"), dash, "remove the last chart")).json()
    assert edited["usage"]["calls"] == 2 and edited["usage"]["input_tokens"] == 200

    usage = await client.get(f"/dashboards/{dash['id']}/usage", headers=as_("ana"))
    assert usage.status_code == 200, usage.text
    body = usage.json()
    assert body["total"]["calls"] == 3
    assert (body["total"]["input_tokens"], body["total"]["output_tokens"]) == (300, 60)
    assert [r["step"] for r in body["recent"]][-1] == "First dashboard"
    assert {r["step"] for r in body["recent"][:2]} == {"Chat edit"}

    # The owner and admins see it; a colleague it is shared with and other orgs don't.
    from tests.conftest import ORG_B
    from tests.test_sharing import share

    await share(client, as_, dash, people=["bea"])
    where = f"/dashboards/{dash['id']}/usage"
    assert (await client.get(where, headers=as_("bea"))).status_code == 404
    assert (await client.get(where, headers=as_("bea", role="admin"))).status_code == 200
    assert (await client.get(where, headers=as_("cat", org=ORG_B, role="admin"))).status_code == 404


def percent_dashboard(percents):
    return lambda request: tool_reply("submit_dashboard", {"title": "Rates", "percents": percents,
        "amounts": ["Quantity"],
        "charts": [
            {"title": "Sales", "type": "kpi", "y": {"field": "Sales", "agg": "sum"}},
            {"title": "Discount", "type": "kpi", "y": {"field": "Discount", "agg": "avg"}},
            {"title": "By region", "type": "bar", "x": {"field": "Region"},
             "y": {"field": "Discount", "agg": "avg"}},
        ]})  # fmt: skip


async def test_the_ai_marks_fractions_as_percentages_when_the_data_agrees(client, as_, platform):
    # Which numbers are shares or rates is the model's call; the values must lie in 0..1.
    answers = iter(
        [percent_dashboard(["Sales", "Region", "Nope"]), percent_dashboard(["Discount"])]
    )
    platform.answer = lambda request: next(answers)(request)
    dash = await upload(client, as_("ana"))
    assert dash["title"] == "Rates"
    said = [m.content for m in platform.requests[-1].messages if isinstance(m.content, str)][-1]
    assert "percents: 'Sales' runs from" in said and "not between 0 and 1" in said
    assert "percents: 'Region' is text, not a number column" in said
    assert "percents: there is no column 'Nope'" in said
    got = (await client.get(f"/dashboards/{dash['id']}", headers=as_("ana"))).json()["dashboard"]
    assert {"source": "s1", "field": "Discount", "label": None, "role": None, "hidden": False,
            "agg": None, "format": "percent", "kind": None} in got["spec"]["fields"]  # fmt: skip
    shown = {c["name"]: c for c in got["sources"][0]["profile"]["columns"]}
    assert shown["Discount"]["format"] == "percent"


async def test_a_question_is_answered_from_the_charts_own_values(client, as_, platform):
    dash = await upload(client, as_("ana"))  # good_dashboard: a total and a bar per category
    seen = []

    def answer(request):
        values = asked(request)["chart_values"]
        seen.append(values)
        line = next(v for c in values.values() for v in c["values"] if ":" in v)
        return tool_reply("submit_edit", {"reply": f"From the chart, {line}.", "ops": []})

    platform.answer = answer
    got = await chat(client, as_("ana"), dash, "Which region sells the most?")
    assert got.status_code == 200, got.text
    assert got.json()["changed"] is False
    assert got.json()["reply"].startswith("From the chart, ")
    # Each chart's title and its values, the way the charts write them.
    assert any(c["title"].startswith("By ") for c in seen[0].values())


async def test_an_answer_written_as_plain_text_is_kept_and_invented_numbers_go_back(
    client, as_, platform
):
    dash = await upload(client, as_("ana"))
    answers = iter([
        tool_reply("submit_edit", None, text="Sales reached 98765432 last year."),
        tool_reply("submit_edit", None, text="No chart shows sales by year; I can add one."),
    ])  # fmt: skip
    platform.answer = lambda request: next(answers)
    platform.requests.clear()
    got = await chat(client, as_("ana"), dash, "How much did we sell last year?")
    assert got.status_code == 200, got.text
    assert got.json()["reply"] == "No chart shows sales by year; I can add one."
    assert got.json()["changed"] is False
    feedback = platform.requests[1].messages[-1].content
    assert "these numbers are not in chart_values: 98765432" in feedback


async def test_a_retry_after_a_failed_change_sees_which_one_failed(client, as_, platform):
    dash = await upload(client, as_("ana"))
    platform.answer = lambda request: tool_reply("submit_edit", None, text="")  # no answer
    await chat(client, as_("ana"), dash, "Show the top products")
    platform.requests.clear()
    await chat(client, as_("ana"), dash, "retry")
    earlier = asked(platform.requests[0])["earlier_messages"]
    assert earlier[-2] == {"from": "person", "text": "Show the top products"}
    assert earlier[-1]["failed"] is True


async def test_changes_written_out_as_json_are_made_not_shown(client, as_, platform):
    # Some models write the tool's arguments as text; shown as the reply, the person saw code
    # and nothing changed (found testing live). A broken one goes back to the model.
    dash = await upload(client, as_("ana"))
    edit = {
        "reply": "Renamed the dashboard.",
        "ops": [{"op": "set_title", "chart_id": None, "title": "Sales at a glance"}],
    }
    answers = iter([
        tool_reply("submit_edit", None, text='{"reply": "Renamed", "ops": [{"op": "set_ti'),
        tool_reply("submit_edit", None, text="```json\n" + json.dumps(edit) + "\n```"),
    ])  # fmt: skip
    platform.answer = lambda request: next(answers)
    platform.requests.clear()
    got = await chat(client, as_("ana"), dash, "Call it Sales at a glance")
    assert got.status_code == 200, got.text
    assert got.json()["changed"] is True
    assert got.json()["reply"] == "Renamed the dashboard."
    assert got.json()["dashboard"]["spec"]["title"] == "Sales at a glance"
    assert "not by writing them" in platform.requests[1].messages[-1].content


async def test_a_whole_new_layout_from_one_description_is_not_too_many_changes(
    client, as_, platform
):
    dash = await upload(client, as_("ana"))
    titles = [f"T{i}" for i in range(12)]
    platform.answer = edit_answer("Retitled every chart and the dashboard.", [
        {"op": "set_title", "chart_id": None, "title": "Sales overview"},
        *[{"op": "add_filter", "scope": "dashboard",
           "filter": {"field": "Region", "op": "in", "values": ["West"]}}],
        *[{"op": "set_title", "chart_id": "c1", "title": t} for t in titles],
    ])  # fmt: skip
    got = await chat(client, as_("ana"), dash, "Sales overview: revenue by month, by region")
    assert got.status_code == 200, got.text
    assert got.json()["changed"] is True


async def test_the_model_reads_the_conversation_so_a_retry_means_the_last_request(
    client, as_, platform
):
    dash = await upload(client, as_("ana"))
    await chat(client, as_("ana"), dash, "Make the bars blue")  # default answer: a question
    platform.requests.clear()
    await chat(client, as_("ana"), dash, "retry")
    earlier = asked(platform.requests[0])["earlier_messages"]
    assert earlier == [
        {"from": "person", "text": "Make the bars blue"},
        {"from": "agent", "text": "Which chart do you mean?"},
    ]


async def ask_upload(client, headers, ask):
    files = {"file": ("orders.csv", SAMPLE_CSV.read_bytes(), "text/csv")}
    response = await client.post("/datasets", files=files, data={"ask": ask}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["dashboard"]


async def test_a_description_on_the_start_page_shapes_the_first_dashboard(client, as_, platform):
    seen = []

    def answer(request):
        seen.append(asked(request))
        return tool_reply("submit_dashboard", {"title": "Sales overview",
            "amounts": ["Quantity"], "charts": [
            {"title": "Sales", "type": "kpi", "y": {"field": "Sales", "agg": "sum"}},
            {"title": "By month", "type": "line",
             "x": {"field": "Order Date", "date_part": "month"},
             "y": {"field": "Sales", "agg": "sum"}},
            {"title": "By region", "type": "bar", "x": {"field": "Region"},
             "y": {"field": "Sales", "agg": "sum"}},
        ], "filters": [{"field": "Category", "op": "in", "values": ["Furniture"]}]})  # fmt: skip

    platform.answer = answer
    ask = "Sales by month and by region, with a filter for category"
    dash = await ask_upload(client, as_("ana"), ask)
    assert seen[0]["request"] == ask
    assert dash["title"] == "Sales overview"
    assert [f["field"] for f in dash["spec"]["filters"]] == ["Category"]
    # The chat starts with the description and what came of it.
    history = (await client.get(f"/dashboards/{dash['id']}/chat", headers=as_("ana"))).json()
    assert [(m["role"], m["text"]) for m in history["messages"]] == [
        ("person", ask), ("agent", service.BUILT_AS_ASKED),
    ]  # fmt: skip

    # When the AI can't follow it, the automatic dashboard, and the chat says so.
    platform.models = []
    dash = await ask_upload(client, as_("ana"), ask)
    history = (await client.get(f"/dashboards/{dash['id']}/chat", headers=as_("ana"))).json()
    assert history["messages"][-1]["text"] == service.BUILT_WITHOUT_ASK


async def test_every_whole_number_column_is_judged_and_number_cards_are_not_repeated(
    client, as_, platform
):
    # The model must say whether each whole-number column is a code or an amount, keep to one
    # row of distinct number cards, and is sent back until it does.
    cards = [{"title": f"Sales {i}", "type": "kpi", "y": {"field": "Sales", "agg": "sum"}}
             for i in range(2)]  # fmt: skip
    answers = iter([
        tool_reply("submit_dashboard", {"title": "First", "codes": [], "amounts": [],
                                        "charts": cards + [cards[0]]}),
        tool_reply("submit_dashboard", {"title": "Good", "codes": ["Quantity"], "amounts": [],
            "charts": [
                {"title": "Sales", "type": "kpi", "y": {"field": "Sales", "agg": "sum"}},
                {"title": "Profit", "type": "kpi", "y": {"field": "Profit", "agg": "sum"}},
                {"title": "Orders", "type": "kpi", "y": {"field": "Order ID", "agg": "countd"}},
                {"title": "By region", "type": "bar", "x": {"field": "Region"},
                 "y": {"field": "Sales", "agg": "sum"}},
            ]}),
    ])  # fmt: skip
    platform.answer = lambda request: next(answers)
    dash = await upload(client, as_("ana"))
    assert dash["title"] == "Good"
    feedback = platform.requests[1].messages[-1].content
    assert "not yet judged: 'Quantity'" in feedback
    assert "repeats another card" in feedback
    # No layout asked for: the cards share one short row, the chart sits right under them.
    pos = {c["title"]: c["position"] for c in dash["spec"]["charts"]}
    assert {p["row"] for t, p in pos.items() if t != "By region"} == {0}
    assert {p["h"] for t, p in pos.items() if t != "By region"} == {2}
    assert pos["By region"]["row"] == 2


async def test_chat_adds_a_parameter_a_line_at_it_and_a_share_of_total(client, as_, platform):
    dash = await upload(client, as_("ana"))
    chart = next(c for c in dash["spec"]["charts"] if c["type"] in ("bar", "bar_horizontal"))
    platform.answer = edit_answer("Added a target line and shares.", [
        {"op": "add_parameter", "parameter": {"name": "Target", "type": "number",
                                              "value": 1000, "min": 0, "max": 5000}},
        # Models send every key; unrelated nulls must not clear anything.
        {"op": "set_chart_options", "chart_id": chart["id"], "calc": "pct_total",
         "lines": [{"kind": "parameter", "parameter": "Target", "value": None}],
         "tooltip": None, "control": None},
    ])  # fmt: skip
    response = await chat(client, as_("ana"), dash, "add a target and show shares")
    assert response.status_code == 200, response.text
    spec = response.json()["dashboard"]["spec"]
    assert spec["parameters"][0]["name"] == "Target"
    changed = next(c for c in spec["charts"] if c["id"] == chart["id"])
    assert changed["calc"] == "pct_total"
    assert changed["lines"] == [{"kind": "parameter", "parameter": "Target", "value": None,
                                 "label": None}]  # fmt: skip
    data = (await client.get(f"/dashboards/{dash['id']}/data",
                             headers=as_("ana"))).json()  # fmt: skip
    shares = [r["y"] for r in data["charts"][chart["id"]]["rows"]]
    assert sum(shares) == pytest.approx(1.0)
    assert data["charts"][chart["id"]]["lines"][0]["values"] == [1000.0]


async def test_chat_adds_a_calculated_field_and_charts_it(client, as_, platform):
    # "Add profit ratio = profit / sales and chart it by region": refused before, as chat's
    # operations had no add_calc. Its values come from the data, never from the model.
    dash = await upload(client, as_("ana"))
    platform.answer = edit_answer("Added Profit ratio and charted it by region.", [
        {"op": "add_calc", "name": "Profit ratio", "formula": "[Profit] / [Sales]",
         "column": {"name": "Profit ratio", "type": "string", "distinct": 1}},
        {"op": "add_chart", "chart": {"type": "bar", "title": "Profit ratio by region",
                                      "x": {"field": "Region"},
                                      "y": {"field": "Profit ratio", "agg": "avg"}}},
    ])  # fmt: skip
    response = await chat(client, as_("ana"), dash, "add profit ratio and chart it by region")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["changed"] is True
    calc = body["dashboard"]["spec"]["calcs"][0]
    assert calc["name"] == "Profit ratio" and calc["column"]["type"] == "number"
    chart = body["dashboard"]["spec"]["charts"][-1]
    data = (await client.get(f"/dashboards/{dash['id']}/data", headers=as_("ana"))).json()
    ratios = [r["y"] for r in data["charts"][chart["id"]]["rows"]]
    assert ratios and all(-1 < r < 1 for r in ratios)
