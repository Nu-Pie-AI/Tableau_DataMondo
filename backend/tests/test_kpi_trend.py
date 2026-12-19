"""Number cards with a trend (docs/spec.md section 5.7): a date on the card's x gives a small
line and the change since the period before, in the preview and in the workbook."""

from __future__ import annotations

from lxml import etree

from app.tableau_builder import ops, query, rules
from app.tableau_builder.tableau import twb, validate
from tests.helpers import sample_parquet


def main_zones(root):
    """The dashboards' own zones, not their phone layouts'."""
    return root.iterfind("dashboards/dashboard/zones//zone")


def _sample(tmp_path):
    return sample_parquet(tmp_path)


def test_rules_give_number_cards_a_trend_when_the_file_has_a_date(tmp_path):
    _, profile = _sample(tmp_path)
    spec = rules.build(profile, "ds-1", "orders.csv")
    kpis = [c for c in spec.charts if c.type == "kpi"]
    assert kpis and all(c.x is not None and c.x.date_part for c in kpis)
    assert ops.check_spec(spec, profile) == []


def test_a_card_trend_is_its_number_per_period_oldest_first(tmp_path):
    path, profile = _sample(tmp_path)
    spec = rules.build(profile, "ds-1", "orders.csv")
    card = next(c for c in spec.charts if c.type == "kpi")
    data = query.dashboard_data(spec, profile, path)[card.id]
    series = data["series"]
    assert len(series) >= 2
    assert [p["x"] for p in series] == sorted(p["x"] for p in series)
    # The last periods only, each a part of the card's own number.
    assert len(series) <= query.MAX_TREND
    assert sum(p["y"] for p in series) <= data["rows"][0]["y"] + 1e-6


def test_a_trend_must_be_a_date(tmp_path):
    _, profile = _sample(tmp_path)
    spec = rules.build(profile, "ds-1", "orders.csv")
    card = next(c for c in spec.charts if c.type == "kpi")
    text = next(c["name"] for c in profile["columns"] if c["type"] == "text")
    bad = card.model_copy(
        update={"x": card.x.model_copy(update={"field": text, "date_part": None})}
    )
    problems = ops.check_spec(spec.model_copy(update={"charts": [bad]}), profile)
    assert any("trend" in p for p in problems)


def test_the_workbook_puts_the_trend_line_under_the_number(tmp_path):
    _, profile = _sample(tmp_path)
    spec = rules.build(profile, "ds-1", "orders.csv")
    xml, names, _ = twb.build_twb(spec, profile, caption="orders",
                                  hyper_path="Data/Extracts/orders.hyper")  # fmt: skip
    assert validate.xsd_problems(xml) == []
    assert validate.reference_problems(xml) == []
    root = etree.fromstring(xml)
    for card in (c for c in spec.charts if c.type == "kpi"):
        name = names[card.id]
        spark = root.find(f"worksheets/worksheet[@name='{name} trend']")
        assert spark is not None
        # A line over the date, its axes hidden.
        assert spark.find(".//pane/mark").get("class") == "Line"
        hidden = spark.findall(".//style-rule[@element='axis']/format[@attr='display']")
        assert {f.get("scope") for f in hidden} == {"rows", "cols"}
        # On the dashboard: the number on top with the card's width (so it fits), the line
        # under it in a thin strip of fixed height.
        pair = next(
            z
            for z in main_zones(root)
            if [c.get("name") for c in z if c.tag == "zone"] == [name, f"{name} trend"]
        )
        assert pair.get("param") == "vert"
        number, line = [c for c in pair if c.tag == "zone"]
        assert number.get("w") == line.get("w") == pair.get("w")
        assert line.get("is-fixed") == "true" and line.get("fixed-size") == str(twb.TREND_PX)
        assert int(line.get("h")) < int(number.get("h"))


def test_a_card_trend_is_set_and_cleared_by_set_field(tmp_path):
    _, profile = _sample(tmp_path)
    spec = rules.build(profile, "ds-1", "orders.csv")
    card = next(c for c in spec.charts if c.type == "kpi")
    off, problems = ops.apply(
        spec,
        ops.parse_ops([{"op": "set_field", "chart_id": card.id, "axis": "x", "field": None}])[0],
        profile,
    )
    assert problems == [] and next(c for c in off.charts if c.id == card.id).x is None
    on, problems = ops.apply(
        off,
        ops.parse_ops(
            [{"op": "set_field", "chart_id": card.id, "axis": "x", "field": "Order Date"}]
        )[0],
        profile,
    )
    assert problems == []
    trend = next(c for c in on.charts if c.id == card.id).x
    assert (trend.field, trend.date_part) == ("Order Date", "month")
