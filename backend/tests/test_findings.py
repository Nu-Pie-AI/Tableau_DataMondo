"""Key findings and their AI summary (docs/spec.md sections 5.4 and 7.3)."""

from __future__ import annotations

from sqlalchemy import select

from app.core.models import AiUsage
from app.tableau_builder import findings, service
from app.tableau_builder.spec import Chart, Spec
from tests.fakes import asked, good_dashboard, tool_reply
from tests.test_ai import upload


def chart(type_, title="Sales by Region", date_part=None):
    return Chart(id="c1", title=title, type=type_, x={"field": "x", "date_part": date_part},
                 y={"field": "Sales", "agg": "sum"})  # fmt: skip


def test_a_bar_chart_says_who_leads_and_by_how_much():
    rows = [{"x": "East", "y": 300.0}, {"x": "West", "y": 500.0}, {"x": "South", "y": 200.0}]
    assert findings.chart_findings(chart("bar"), rows) == [
        "West leads Sales by Region with 50% of the total (500).",
        "The lowest in Sales by Region is South at 200.",
    ]


def test_negative_values_get_no_share():
    rows = [{"x": "A", "y": -5.0}, {"x": "B", "y": 12.5}]
    assert findings.chart_findings(chart("bar", "Profit"), rows) == [
        "B is highest in Profit at 12.5."
    ]


def test_a_line_says_its_peak_and_its_change():
    rows = [{"x": "2024-01-01", "y": 4000.0}, {"x": "2024-02-01", "y": 5412.0},
            {"x": "2024-03-01", "y": 4600.0}]  # fmt: skip
    assert findings.chart_findings(chart("line", "Sales", "month"), rows) == [
        "Sales peaked in Feb 2024 at 5.41k.",
        "From Jan 2024 to Mar 2024, Sales went up 15% (4k to 4.6k).",
    ]


def test_a_heatmap_names_its_biggest_cell_and_kpis_say_nothing():
    rows = [{"x": "East", "color": "Tech", "y": 9.0}, {"x": "West", "color": None, "y": 11.0}]
    assert findings.chart_findings(chart("heatmap", "Sales"), rows) == [
        "The biggest value in Sales is West / (blank) at 11."
    ]
    assert findings.chart_findings(chart("kpi"), [{"y": 5.0}]) == []
    assert findings.chart_findings(chart("bar"), [{"x": "only", "y": 1.0}]) == []
    flat = [{"x": "2024-01-01", "y": 0.0}, {"x": "2024-02-01", "y": 0.0}]
    assert findings.chart_findings(chart("line", "Sales", "month"), flat) == []


def test_a_percent_chart_writes_its_values_as_percentages():
    """Found end to end: a share-of-total pie's finding said "at 0.0312" for 3.1%."""
    rows = [{"x": "Furniture", "y": 0.2994}, {"x": "Office", "y": 0.0312},
            {"x": "Technology", "y": 0.6694}]  # fmt: skip
    share = chart("pie", "Share of Sales").model_copy(update={"calc": "pct_total"})
    assert findings.chart_findings(share, rows) == [
        "Technology leads Share of Sales with 67% of the total.",
        "The lowest in Share of Sales is Office at 3.1%.",
    ]
    # A measure the person formatted as a percent reads the same way.
    rate = Chart(id="c1", title="Progress", type="bar", x={"field": "x"},
                 y={"field": "Done", "agg": "avg"})  # fmt: skip
    spec = Spec(title="T", dataset_id="d", charts=[rate],
                fields=[{"field": "Done", "format": "percent"}])  # fmt: skip
    rows = [{"x": "A", "y": 0.25}, {"x": "B", "y": 0.5}, {"x": "C", "y": 0.75}]
    assert findings.chart_findings(rate, rows, spec)[1] == "The lowest in Progress is A at 25%."
    assert findings.chart_findings(rate, rows)[1] == "The lowest in Progress is A at 0.25."


def test_short_numbers_and_the_numbers_in_a_text():
    assert [findings.short(v) for v in (5412, 0.256, 1_250_000, 42, -3400)] == [
        "5.41k", "0.256", "1.25M", "42", "-3.4k",
    ]  # fmt: skip
    assert findings.numbers_in("Up 15% to 5,412 (3.2k)") == {"15", "5412", "3.2"}


def test_findings_stop_at_six():
    spec = Spec(title="T", dataset_id="d", charts=[
        Chart(id=f"c{i}", title=f"C{i}", type="bar", x={"field": "x"}, y={"field": "y"})
        for i in range(5)
    ])  # fmt: skip
    rows = [{"x": "a", "y": 1.0}, {"x": "b", "y": 2.0}, {"x": "c", "y": 3.0}]
    data = {c.id: {"rows": rows} for c in spec.charts}
    assert len(findings.findings(spec, data)) == findings.MAX_FINDINGS


async def test_the_findings_route_reads_the_dashboard(client, as_):
    dash = await upload(client, as_("ana"))
    response = await client.get(f"/dashboards/{dash['id']}/findings", headers=as_("ana"))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["version"] == 1
    assert body["findings"] and all(f["chart_id"] and f["text"] for f in body["findings"])
    other = await client.get(f"/dashboards/{dash['id']}/findings", headers=as_("bea"))
    assert other.status_code == 404


def summary_answer(text):
    def answer(request):
        if request.tools[0].name == "submit_summary":
            return tool_reply("submit_summary", {"summary": text(request)})
        return good_dashboard(request)

    return answer


async def test_the_ai_summary_uses_only_the_findings_numbers(client, as_, platform, db):
    dash = await upload(client, as_("ana"))
    first = lambda request: asked(request)["findings"][0]  # noqa: E731
    platform.answer = summary_answer(lambda request: "In short: " + first(request))
    response = await client.post(f"/dashboards/{dash['id']}/summary", json={}, headers=as_("ana"))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"].startswith("In short: ") and body["message"] is None
    async with db() as session:
        steps = [u.step for u in (await session.scalars(select(AiUsage))).all()]
    assert steps[-1] == "dashboard_summary"


async def test_an_invented_number_goes_back_and_then_falls_back(client, as_, platform):
    dash = await upload(client, as_("ana"))
    platform.requests.clear()
    platform.answer = summary_answer(lambda request: "Sales grew 987654% this year.")
    body = (
        await client.post(f"/dashboards/{dash['id']}/summary", json={}, headers=as_("ana"))
    ).json()
    assert body["summary"] is None and body["message"] == service.SUMMARY_FAILED
    assert body["findings"]
    assert len(platform.requests) == 3  # the answer and two repairs
    assert "987654" in platform.requests[1].messages[-1].content
    platform.models = []
    body = (
        await client.post(f"/dashboards/{dash['id']}/summary", json={}, headers=as_("ana"))
    ).json()
    assert body["message"] == service.SUMMARY_UNAVAILABLE
