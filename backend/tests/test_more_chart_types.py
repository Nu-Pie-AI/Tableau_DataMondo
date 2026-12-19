"""Donut, treemap, packed bubbles and histogram (docs/spec.md 5.3): asked for in chat and
refused or swapped for another chart before (found testing chat live)."""

from __future__ import annotations

from lxml import etree

from app.tableau_builder import ai, ops, query, rules
from app.tableau_builder.tableau import twb, validate
from tests.helpers import sample_parquet

NEW = {
    "histogram": {"x": {"field": "Sales"}, "y": {"field": "Sales", "agg": "count"}},
    "treemap": {"x": {"field": "State"}, "y": {"field": "Sales", "agg": "sum"}},
    "bubble": {"x": {"field": "State"}, "y": {"field": "Profit", "agg": "sum"}},
    "donut": {"x": {"field": "Region"}, "y": {"field": "Sales", "agg": "sum"}},
}


def _spec(profile, **only):
    spec = rules.build(profile, "ds-1", "orders.csv")
    charts = only or NEW
    parsed, problems = ops.parse_ops(
        [{"op": "add_chart", "chart": {"type": t, "title": t, **c}} for t, c in charts.items()]
    )
    assert problems == []
    return ops.apply(spec, parsed, profile)


def test_each_new_chart_is_accepted_and_has_data(tmp_path):
    parquet, profile = sample_parquet(tmp_path)
    spec, problems = _spec(profile)
    assert problems == []
    data = query.dashboard_data(spec, profile, parquet)
    for chart in spec.charts[-4:]:
        assert data[chart.id]["rows"], chart.type


def test_histogram_bins_are_round_and_count_every_row(tmp_path):
    parquet, profile = sample_parquet(tmp_path)
    spec, _ = _spec(profile, histogram=NEW["histogram"])
    rows = query.dashboard_data(spec, profile, parquet)[spec.charts[-1].id]["rows"]
    sales = next(c for c in profile["columns"] if c["name"] == "Sales")
    size = query.bin_size(sales)
    assert [r["x"] for r in rows] == sorted(r["x"] for r in rows)
    assert all(r["x"] % size == 0 for r in rows)
    assert sum(r["y"] for r in rows) == profile["row_count"]
    assert 5 <= len(rows) <= 21


def test_bin_size_is_a_round_number():
    assert query.bin_size({"min": 0, "max": 1999, "type": "number"}) == 200
    assert query.bin_size({"min": 1, "max": 7, "type": "integer"}) == 1
    assert query.bin_size({"min": 0, "max": 0.9, "type": "number"}) == 0.1
    assert query.bin_size({"min": None, "max": None, "type": "number"}) == 1


def test_the_new_charts_are_refused_when_they_cannot_work(tmp_path):
    _, profile = sample_parquet(tmp_path)
    cols = {c["name"]: c for c in profile["columns"]}
    from app.tableau_builder.spec import Chart

    def problems(chart):
        return ops.check_chart(Chart.model_validate({"id": "c1", "title": "t", **chart}), cols, "c")

    assert any("number field on x" in p for p in problems({"type": "histogram", **NEW["treemap"]}))
    summed = {"x": {"field": "Sales"}, "y": {"field": "Sales", "agg": "sum"}}
    assert any("count" in p for p in problems({"type": "histogram", **summed}))
    colored = {**NEW["treemap"], "color": {"field": "Region"}}
    assert any("can't be colored" in p for p in problems({"type": "treemap", **colored}))


def test_the_workbook_writes_each_chart_the_tableau_way(tmp_path):
    _, profile = sample_parquet(tmp_path)
    spec, _ = _spec(profile)
    xml, names, _ = twb.build_twb(spec, profile, caption="orders", hyper_path="x.hyper")
    assert validate.problems(xml) == []
    root = etree.fromstring(xml)
    by_type = {c.type: c for c in spec.charts[-4:]}

    def sheet(t):
        return root.find(f"worksheets/worksheet[@name='{names[by_type[t].id]}']")

    def marks(t):
        return [m.get("class") for m in sheet(t).iter("mark")]

    assert marks("treemap") == ["Square"] and sheet("treemap").find(".//encodings/size") is not None
    assert marks("bubble") == ["Circle"]
    # A donut: the pie, then the circle that makes the hole, on two zero axes folded together.
    assert marks("donut")[-2:] == ["Pie", "Circle"]
    assert root.xpath("//datasource/column[@name='[Donut zero]'][@hidden='true']")
    # A histogram: bars along the hidden bin field, the same width as the preview's.
    assert marks("histogram") == ["Bar"]
    sales = next(c for c in profile["columns"] if c["name"] == "Sales")
    binned = root.xpath("//datasource/column[@name='[Sales (bin)]']")[0]
    size = query.bin_size(sales)
    assert binned.get("hidden") == "true"
    assert binned.find("calculation").get("formula") == f"FLOOR([Sales] / {size!r}) * {size!r}"
    assert "Sales (bin)" in sheet("histogram").findtext(".//cols")


def test_the_ai_is_told_about_the_new_chart_types():
    for t in NEW:
        assert t in ai.CHART_RULES
