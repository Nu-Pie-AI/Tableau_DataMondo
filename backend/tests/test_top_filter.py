"""Top and bottom filters (docs/spec.md 5.4): "the top 10 products by sales". A chart only
sorted still showed every value while its title said top 10 (found testing chat live)."""

from __future__ import annotations

from lxml import etree

from app.tableau_builder import ops, query, rules
from app.tableau_builder.tableau import twb, validate
from tests.helpers import sample_parquet


def _with(profile, op, n=3, **extra):
    spec = rules.build(profile, "ds-1", "orders.csv")
    parsed, problems = ops.parse_ops([{"op": "add_chart", "chart": {
        "type": "bar_horizontal", "title": f"{op} {n} states", "x": {"field": "State"},
        "y": {"field": "Sales", "agg": "sum"}, "sort": {"by": "y", "dir": "desc"},
        "filters": [{"field": "State", "op": op, "n": n, "by": "Sales", **extra}]}}])  # fmt: skip
    assert problems == []
    return ops.apply(spec, parsed, profile)


def test_top_and_bottom_keep_the_n_largest_and_smallest(tmp_path):
    parquet, profile = sample_parquet(tmp_path)
    totals = {}
    for op in ("top", "bottom"):
        spec, problems = _with(profile, op)
        assert problems == []
        chart = spec.charts[-1]
        rows = query.dashboard_data(spec, profile, parquet)[chart.id]["rows"]
        totals[op] = [r["y"] for r in rows]
    # Every state's total, to compare with.
    spec, _ = _with(profile, "top", n=1000)
    every = sorted(
        (r["y"] for r in query.dashboard_data(spec, profile, parquet)[spec.charts[-1].id]["rows"]),
        reverse=True,
    )
    assert totals["top"] == every[:3]
    assert sorted(totals["bottom"], reverse=True) == every[-3:]


def test_the_workbook_writes_tableaus_top_filter(tmp_path):
    _, profile = sample_parquet(tmp_path)
    spec, _ = _with(profile, "bottom", n=5, agg="avg")
    xml, names, _ = twb.build_twb(spec, profile, caption="orders", hyper_path="x.hyper")
    assert validate.problems(xml) == []
    sheet = etree.fromstring(xml).find(f"worksheets/worksheet[@name='{names[spec.charts[-1].id]}']")
    end = sheet.find(".//filter[@class='categorical']/groupfilter")
    assert (end.get("function"), end.get("end"), end.get("count")) == ("end", "bottom", "5")
    order = end.find("groupfilter")
    assert (order.get("function"), order.get("expression")) == ("order", "AVG([Sales])")
    assert order.find("groupfilter").get("function") == "level-members"


def test_a_top_filter_needs_a_category_a_count_and_a_measure(tmp_path):
    _, profile = sample_parquet(tmp_path)
    cols = {c["name"]: c for c in profile["columns"]}
    from app.tableau_builder.spec import Filter

    def problems(**f):
        return ops.check_filter(Filter.model_validate({"op": "top", **f}), cols, "f")

    assert problems(field="State", n=3, by="Sales") == []
    assert problems(field="State", n=3, by="Region", agg="countd") == []
    assert any("needs n" in p for p in problems(field="State", by="Sales"))
    assert any("needs by" in p for p in problems(field="State", n=3))
    assert any("isn't a number" in p for p in problems(field="State", n=3, by="Region"))
    assert any("category" in p for p in problems(field="Sales", n=3, by="Profit"))
