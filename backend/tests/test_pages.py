"""Workbook pages (docs/spec.md section 5.7): named tabs, each with its own grid, each a
dashboard tab in the Tableau workbook."""

from __future__ import annotations

import pytest
from lxml import etree

from app.tableau_builder import ops, rules
from app.tableau_builder.spec import Spec
from app.tableau_builder.tableau import twb, validate
from tests.helpers import sample_parquet


@pytest.fixture(scope="module")
def profile(tmp_path_factory):
    return sample_parquet(tmp_path_factory.mktemp("pages"))[1]


def run(spec: Spec, profile, *raw):
    parsed, problems = ops.parse_ops(list(raw))
    assert problems == []
    return ops.apply(spec, parsed, profile)


def ok(spec: Spec, profile, *raw) -> Spec:
    new, problems = run(spec, profile, *raw)
    assert problems == [], problems
    assert new is not None
    return new


def tabs(xml: bytes) -> list[str]:
    return [d.get("name") for d in etree.fromstring(xml).iterfind("dashboards/dashboard")]


def test_a_dashboard_starts_with_one_page_and_keeps_its_old_shape(profile):
    spec = rules.build(profile, "ds-1", "orders.csv")
    assert spec.pages == [] and [p.name for p in spec.page_list()] == ["Overview"]
    assert all(c.page is None and spec.page_of(c) == "p1" for c in spec.charts)
    xml, _, first = twb.build_twb(spec, profile, caption="o", hyper_path="Data/Extracts/o.hyper")
    assert first == spec.title and tabs(xml)[0] == spec.title


def test_pages_are_added_renamed_and_hold_their_own_charts(profile):
    spec = rules.build(profile, "ds-1", "orders.csv")
    moved = spec.charts[-1].id
    spec = ok(
        spec, profile,
        {"op": "add_page", "name": "Territory detail"},
        {"op": "set_page", "chart_id": moved, "page_id": "p2"},
        {"op": "add_chart", "chart": {"title": "Quantity by region", "type": "bar", "page": "p2",
         "x": {"field": "Region"}, "y": {"field": "Quantity", "agg": "sum"}}},
        {"op": "rename_page", "page_id": "p1", "name": "Summary"},
    )  # fmt: skip
    assert [(p.id, p.name) for p in spec.pages] == [("p1", "Summary"), ("p2", "Territory detail")]
    second = spec.charts_on("p2")
    assert [c.title for c in second][0] == next(c.title for c in spec.charts if c.id == moved)
    assert len(second) == 2
    # Each page has its own grid: the moved chart starts at the top of its page.
    assert min(c.position.row for c in second) == 0
    xml, names, _ = twb.build_twb(spec, profile, caption="o", hyper_path="Data/Extracts/o.hyper")
    assert validate.problems(xml) == []
    assert tabs(xml) == ["Summary", "Territory detail"]
    p2 = etree.fromstring(xml).find("dashboards/dashboard[@name='Territory detail']")
    shown = {z.get("name") for z in p2.find("zones").iter("zone") if z.get("name")}
    assert {names[c.id] for c in second} <= shown
    assert names[spec.charts_on("p1")[0].id] not in shown


def test_removing_a_page_brings_its_charts_back(profile):
    spec = rules.build(profile, "ds-1", "orders.csv")
    count = len(spec.charts)
    spec = ok(spec, profile, {"op": "add_page", "name": "More"},
              {"op": "set_page", "chart_id": spec.charts[0].id, "page_id": "p2"})  # fmt: skip
    spec = ok(spec, profile, {"op": "remove_page", "page_id": "p2"})
    assert [p.id for p in spec.pages] == ["p1"] and len(spec.charts_on("p1")) == count
    assert ops.check_layout(spec.charts, spec) == []
    # Removing the first page moves its charts to the next one.
    spec = ok(spec, profile, {"op": "add_page", "name": "Second"})
    spec = ok(spec, profile, {"op": "remove_page", "page_id": "p1"})
    assert [p.name for p in spec.pages] == ["Second"] and len(spec.charts_on("p2")) == count


@pytest.mark.parametrize(
    ("raw", "problem"),
    [
        ({"op": "remove_page", "page_id": "p1"}, "at least one page"),
        ({"op": "rename_page", "page_id": "p9", "name": "X"}, "no page 'p9'"),
        ({"op": "add_page", "name": "overview"}, "already a page"),
        ({"op": "set_page", "chart_id": "c99", "page_id": "p1"}, "no chart 'c99'"),
    ],
)
def test_page_mistakes_are_refused(profile, raw, problem):
    spec = rules.build(profile, "ds-1", "orders.csv")
    new, problems = run(spec, profile, raw)
    assert new is None and any(problem in p for p in problems), problems


def test_a_chart_cannot_point_at_a_missing_page(profile):
    spec = rules.build(profile, "ds-1", "orders.csv")
    chart = {"title": "T", "type": "bar", "page": "p4", "x": {"field": "Region"},
             "y": {"field": "Sales", "agg": "sum"}}  # fmt: skip
    new, problems = run(spec, profile, {"op": "add_chart", "chart": chart})
    assert new is None and any("no page 'p4'" in p for p in problems)


def test_an_empty_page_is_left_out_of_the_workbook(profile):
    spec = ok(
        rules.build(profile, "ds-1", "orders.csv"), profile, {"op": "add_page", "name": "Later"}
    )
    xml, _, _ = twb.build_twb(spec, profile, caption="o", hyper_path="Data/Extracts/o.hyper")
    assert "Later" not in tabs(xml) and tabs(xml)[0] == "Overview"
    assert validate.problems(xml) == []
