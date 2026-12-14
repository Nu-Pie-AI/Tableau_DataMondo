"""Edit operations and their checks (docs/design.md section 5, docs/spec.md section 5.2)."""

from __future__ import annotations

import pytest

from app.tableau_builder import ops, rules
from app.tableau_builder.spec import empty_spec
from tests.helpers import sample_parquet


@pytest.fixture(scope="module")
def profile(tmp_path_factory):
    return sample_parquet(tmp_path_factory.mktemp("ops"))[1]


@pytest.fixture
def spec(profile):
    return rules.build(profile, "ds", "orders.csv")


def run(spec, profile, *raw):
    parsed, problems = ops.parse_ops(list(raw))
    assert problems == []
    return ops.apply(spec, parsed, profile)


def test_rules_dashboard_is_valid(spec, profile):
    assert ops.check_spec(spec, profile) == []
    assert [c.type for c in spec.charts] == ["kpi", "kpi", "kpi", "line", "bar_horizontal", "bar"]
    assert spec.charts[3].x.date_part == "month"
    assert spec.title == "orders overview"


def test_rules_without_measures_or_dates_count_rows():
    profile = {"row_count": 3, "columns": [
        {"name": "Name", "type": "text", "role": "dimension", "distinct": 3, "nulls": 0,
         "min": None, "max": None, "top_values": [], "geo": None},
    ]}  # fmt: skip
    spec = rules.build(profile, "ds", "people.csv")
    assert [(c.type, c.y.agg) for c in spec.charts] == [
        ("kpi", "count"), ("bar_horizontal", "count"),
    ]  # fmt: skip


def test_rules_skip_number_columns_that_would_chart_nothing():
    """Seen with a real export: the first number columns were always 0 or mostly empty, so
    every chart showed 0 or nothing. The rules judge from the values, not the names."""

    def col(name, distinct, nulls=0, role="measure", type_="integer"):
        return {"name": name, "type": type_, "role": role, "distinct": distinct,
                "nulls": nulls, "min": 0, "max": 9, "top_values": [], "geo": None}  # fmt: skip

    profile = {"row_count": 100, "columns": [
        col("always_zero", 1), col("mostly_empty", 20, nulls=90), col("flag", 2),
        col("subtotal", 80), col("total", 85), col("items", 30), col("paid", 85),
        col("Staff", 3, role="dimension", type_="text"),
    ]}  # fmt: skip
    spec = rules.build(profile, "ds", "sales.xlsx")
    assert [c.y.field for c in spec.charts if c.type == "kpi"] == ["subtotal", "total", "items"]
    assert {c.y.field for c in spec.charts if c.type != "kpi"} == {"subtotal"}


def test_add_chart_gets_an_id_and_a_free_spot(spec, profile):
    new, problems = run(spec, profile, {"op": "add_chart", "chart": {
        "title": "Profit by Category", "type": "bar",
        "x": {"field": "Category"}, "y": {"field": "Profit", "agg": "sum"}}})  # fmt: skip
    assert problems == []
    chart = new.charts[-1]
    assert chart.id == "c7"
    assert chart.position.row == 6 and chart.position.col == 6
    assert ops.check_layout(new.charts) == []


def test_unknown_field_and_bad_aggregation_are_refused(spec, profile):
    new, problems = run(
        spec, profile,
        {"op": "set_field", "chart_id": "c5", "axis": "y", "field": "Revenue", "agg": "sum"},
    )  # fmt: skip
    assert new is None and any("'Revenue' is not a column" in p for p in problems)
    new, problems = run(
        spec, profile,
        {"op": "set_field", "chart_id": "c5", "axis": "y", "field": "Region", "agg": "sum"},
    )  # fmt: skip
    assert new is None and any("use count or countd" in p for p in problems)


def test_all_or_nothing(spec, profile):
    new, problems = run(
        spec, profile,
        {"op": "set_title", "chart_id": "c4", "title": "Monthly sales"},
        {"op": "remove_chart", "chart_id": "c99"},
    )  # fmt: skip
    assert new is None and problems == ["ops[1]: there is no chart 'c99'"]
    assert spec.chart("c4").title != "Monthly sales"


def test_set_chart_type_adapts_the_obvious(spec, profile):
    new, problems = run(spec, profile, {"op": "set_chart_type", "chart_id": "c5", "type": "kpi"})
    assert problems == [] and new.chart("c5").x is None and new.chart("c5").sort is None
    new, problems = run(
        spec, profile,
        {"op": "set_chart_type", "chart_id": "c5", "type": "scatter"},
        {"op": "set_field", "chart_id": "c5", "axis": "x", "field": "Profit"},
    )  # fmt: skip
    assert problems == [] and new.chart("c5").y.agg == "none"
    new, problems = run(spec, profile, {"op": "set_chart_type", "chart_id": "c4", "type": "map"})
    assert new is None and any("country or state" in p for p in problems)


def test_date_on_x_gets_a_date_part(spec, profile):
    new, _ = run(
        spec, profile,
        {"op": "set_field", "chart_id": "c5", "axis": "x", "field": "Order Date"},
    )  # fmt: skip
    assert new.chart("c5").x.date_part == "month"


def test_color_rules(spec, profile):
    new, problems = run(spec, profile, {"op": "set_color", "chart_id": "c4", "field": "Region"})
    assert problems == [] and new.chart("c4").color.field == "Region"
    _, problems = run(spec, profile, {"op": "set_color", "chart_id": "c4", "field": "Order ID"})
    assert any("at most 20" in p for p in problems)
    _, problems = run(spec, profile, {"op": "set_color", "chart_id": "c4", "value": "#123456"})
    assert any("color value" in p for p in problems)
    new, problems = run(spec, profile, {"op": "set_color", "chart_id": "c4", "value": "#E15759"})
    assert problems == [] and new.chart("c4").color.value == "#e15759"
    _, problems = run(
        spec, profile, {"op": "set_chart_type", "chart_id": "c5", "type": "bar_stacked"}
    )
    assert any("needs a color field" in p for p in problems)


def test_filters(spec, profile):
    new, problems = run(spec, profile, {"op": "add_filter", "scope": "dashboard",
        "filter": {"field": "Region", "op": "in", "values": ["West"]}})  # fmt: skip
    assert problems == [] and new.filters[0].id == "f1"
    _, problems = run(spec, profile, {"op": "add_filter", "scope": "dashboard",
        "filter": {"field": "Region", "op": "in", "values": ["Mars"]}})  # fmt: skip
    assert any("'Mars' not found" in p for p in problems)
    _, problems = run(spec, profile, {"op": "add_filter", "scope": "c4",
        "filter": {"field": "Region", "op": "last_n", "n": 3, "unit": "month"}})  # fmt: skip
    assert any("last_n works on a date" in p for p in problems)
    removed, problems = run(new, profile, {"op": "remove_filter", "scope": "dashboard",
        "filter_id": "f1"})  # fmt: skip
    assert problems == [] and removed.filters == []


@pytest.mark.parametrize("value", ["abc", True, "nan", "inf"])
def test_number_filter_values_must_be_numbers(spec, profile, value):
    # query.py binds these as numbers; before this check "abc" was a 500 from the query.
    new, problems = run(spec, profile, {"op": "add_filter", "scope": "dashboard",
        "filter": {"field": "Quantity", "op": "in", "values": [2, value]}})  # fmt: skip
    assert new is None
    assert any("'Quantity' holds numbers" in p for p in problems)


def test_number_filter_accepts_numbers_as_text(spec, profile):
    new, problems = run(spec, profile, {"op": "add_filter", "scope": "dashboard",
        "filter": {"field": "Quantity", "op": "not_in", "values": ["2", 3, 4.0]}})  # fmt: skip
    assert problems == [] and new is not None


def test_true_false_filter_values():
    profile = {"row_count": 2, "columns": [
        {"name": "Returned", "type": "boolean", "role": "dimension", "distinct": 2, "nulls": 0,
         "min": None, "max": None, "geo": None,
         "top_values": [{"value": True, "count": 1}, {"value": False, "count": 1}]},
    ]}  # fmt: skip
    spec = rules.build(profile, "ds", "returns.csv")
    for values, ok in ((["true"], True), (["True", False], True), (["maybe"], False)):
        _, problems = run(spec, profile, {"op": "add_filter", "scope": "dashboard",
            "filter": {"field": "Returned", "op": "in", "values": values}})  # fmt: skip
        assert (problems == []) is ok, (values, problems)


def test_layout_overlap_and_grid(spec, profile):
    _, problems = run(spec, profile, {"op": "move_chart", "chart_id": "c4",
        "position": {"col": 6, "row": 2, "w": 6, "h": 4}})  # fmt: skip
    assert any("overlap" in p for p in problems)
    _, problems = run(spec, profile, {"op": "resize_chart", "chart_id": "c4",
        "position": {"col": 8, "row": 2, "w": 6, "h": 4}})  # fmt: skip
    assert problems


def test_at_least_one_chart(profile):
    spec = empty_spec("ds")
    new, problems = ops.apply(spec, [], profile)
    assert new is None and problems == ["a dashboard has 1 to 12 charts"]


def test_badly_shaped_ops_are_explained():
    _, problems = ops.parse_ops([{"op": "explode"}])
    assert problems
    _, problems = ops.parse_ops("nope")
    assert problems == ["ops must be a list of operations"]
