"""The Tableau writer (docs/spec.md section 8): every chart type passes the official 2026.1
XSD and the reference check, and the extract carries exactly the data DuckDB reads."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import duckdb
import pytest
from lxml import etree
from tableauhyperapi import Connection, HyperProcess, Telemetry

from app.tableau_builder import ops, rules
from app.tableau_builder.spec import FIRST_SOURCE, Sort
from app.tableau_builder.tableau import build, twb, validate
from tests.helpers import sample_parquet

CHARTS = {
    "bar": {"x": {"field": "Category"}, "y": {"field": "Sales", "agg": "sum"},
            "sort": {"by": "y", "dir": "desc"}},
    "bar_horizontal": {"x": {"field": "Region"}, "y": {"field": "Profit", "agg": "avg"},
                       "sort": {"by": "x", "dir": "asc"}},
    "bar_stacked": {"x": {"field": "Order Date", "date_part": "quarter"},
                    "y": {"field": "Sales", "agg": "sum"}, "color": {"field": "Region"}},
    "line": {"x": {"field": "Order Date", "date_part": "month"},
             "y": {"field": "Sales", "agg": "sum"}, "color": {"field": "Category"}},
    "area": {"x": {"field": "Order Date", "date_part": "week"},
             "y": {"field": "Quantity", "agg": "max"}},
    "scatter": {"x": {"field": "Profit"}, "y": {"field": "Sales", "agg": "none"},
                "color": {"field": "Region"}},
    "pie": {"x": {"field": "Region"}, "y": {"field": "Sales", "agg": "sum"}},
    "kpi": {"y": {"field": "Order ID", "agg": "countd"}},
    "table": {"x": {"field": "Region"}, "y": {"field": "Sales", "agg": "min"},
              "color": {"field": "Category"}},
    "heatmap": {"x": {"field": "Region"}, "y": {"field": "Sales", "agg": "sum"},
                "color": {"field": "Category"}},
    "map": {"x": {"field": "State"}, "y": {"field": "Profit", "agg": "sum"},
            "color": {"value": "#59a14f"}},
}  # fmt: skip
FILTERS = [
    {"op": "add_filter", "scope": "dashboard",
     "filter": {"field": "Region", "op": "not_in", "values": ["South"]}},
    {"op": "add_filter", "scope": "c1",
     "filter": {"field": "Order Date", "op": "last_n", "n": 12, "unit": "month"}},
    {"op": "add_filter", "scope": "c1",
     "filter": {"field": "Sales", "op": "between", "min": 10, "max": 900}},
    {"op": "add_filter", "scope": "c1",
     "filter": {"field": "Category", "op": "in", "values": ["Technology", "Furniture"]}},
]  # fmt: skip


def main_zones(root):
    """The dashboards' own zones, not their phone layouts'."""
    return root.iterfind("dashboards/dashboard/zones//zone")


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    return sample_parquet(tmp_path_factory.mktemp("tableau"))


def spec_with(profile, chart_type):
    base = rules.build(profile, "ds-1", "orders.csv")
    chart = {"title": f"A {chart_type} chart", "type": chart_type, **CHARTS[chart_type]}
    raw = [{"op": "remove_chart", "chart_id": c.id} for c in base.charts[1:]]
    raw += [{"op": "add_chart", "chart": chart}, *FILTERS]
    parsed, problems = ops.parse_ops(raw)
    assert problems == []
    # c1 is the first KPI; the new chart becomes c2. Chart filters go on c1.
    spec, problems = ops.apply(base, parsed, profile)
    assert problems == [], problems
    return spec


def no_trends(spec):
    """The dashboard with its number cards' trends taken off: one zone per chart, so layout
    tests can match each chart's box (test_kpi_trend checks a card with its trend)."""
    charts = [c.model_copy(update={"x": None}) if c.type == "kpi" else c for c in spec.charts]
    return spec.model_copy(update={"charts": charts})


@pytest.mark.parametrize("chart_type", list(CHARTS))
def test_every_chart_type_passes_the_format_xsd_and_reference_checks(sample, chart_type):
    _, profile = sample
    spec = spec_with(profile, chart_type)
    xml, names, dashboard = twb.build_twb(spec, profile, caption="orders",
                                          hyper_path="Data/Extracts/orders.hyper")  # fmt: skip
    assert validate.format_problems(xml) == []
    assert validate.xsd_problems(xml) == []
    assert validate.reference_problems(xml) == []
    root = etree.fromstring(xml)
    # The format Tableau writes its own workbooks in; 26.1 + ManifestByVersion is refused by
    # Tableau Desktop 2026.3 (checked by opening every chart type there, 14 Dec 2026).
    assert root.get("version") == "18.1" and root.get("original-version") is None
    features = {e.tag for e in root.find("document-format-change-manifest")}
    assert "ManifestByVersion" not in features
    assert {"SheetIdentifierTracking", "SortTagCleanup"} <= features
    layout = root.find("datasources/datasource/layout")
    assert layout.get("dim-percentage") and layout.get("measure-percentage")
    sheet_zones = [z for z in main_zones(root) if z.get("name") and not z.get("type-v2")]
    # A number card with a trend has its trend line's sheet right beside it.
    expected = []
    for c in spec.charts:
        expected.append(names[c.id])
        if c.type == "kpi" and c.x is not None:
            expected.append(f"{names[c.id]} trend")
    assert [z.get("name") for z in sheet_zones] == expected


def test_a_map_has_its_country_and_background_map(sample):
    _, profile = sample
    xml, _, _ = twb.build_twb(spec_with(profile, "map"), profile, caption="o",
                              hyper_path="Data/Extracts/o.hyper")  # fmt: skip
    root = etree.fromstring(xml)
    value = root.find("datasources/datasource/semantic-values/semantic-value")
    assert (value.get("key"), value.get("value")) == ("[Country].[Name]", '"United States"')
    view = next(v for v in root.iterfind("worksheets/worksheet/table/view")
                if v.find("mapsources") is not None)  # fmt: skip
    assert [c.tag for c in view][:3] == ["datasources", "mapsources", "datasource-dependencies"]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda r: r.set("version", "26.1"), "workbook version must be 18.1"),
        (lambda r: r.set("original-version", "26.1"), "without original-version"),
        (
            lambda r: etree.SubElement(
                r.find("document-format-change-manifest"), "ManifestByVersion"
            ),
            "ManifestByVersion",
        ),  # fmt: skip
        (
            lambda r: r.find("datasources/datasource/layout").attrib.pop("dim-percentage"),
            "dim-percentage and measure-percentage",
        ),  # fmt: skip
    ],
)
def test_format_check_catches_what_tableau_refuses(sample, change, expected):
    _, profile = sample
    xml, _, _ = twb.build_twb(rules.build(profile, "ds", "o.csv"), profile, caption="o",
                              hyper_path="Data/Extracts/o.hyper")  # fmt: skip
    root = etree.fromstring(xml)
    change(root)
    problems = validate.problems(etree.tostring(root))
    assert any(expected in p for p in problems), problems


def test_the_rules_dashboard_passes(sample):
    _, profile = sample
    spec = rules.build(profile, "ds-1", "orders.csv")
    xml, _, _ = twb.build_twb(spec, profile, caption="o", hyper_path="Data/Extracts/o.hyper")
    assert validate.problems(xml) == []


def test_field_names_with_brackets_and_quotes(tmp_path):
    from app.tableau_builder import ingest
    from app.tableau_builder.profile import profile_parquet

    target = tmp_path / "d.parquet"
    ingest.to_parquet(b'"Team [A]","Score ""x"""\nRed,1\nBlue,2\n', "t.csv", target)
    profile = profile_parquet(target)
    spec = rules.build(profile, "ds", "t.csv")
    xml, _, _ = twb.build_twb(spec, profile, caption="t", hyper_path="Data/Extracts/t.hyper")
    assert validate.problems(xml) == []
    assert b"[Team [A]]]" in xml


def test_the_reference_check_finds_broken_references(sample):
    _, profile = sample
    spec = rules.build(profile, "ds-1", "orders.csv")
    xml, _, _ = twb.build_twb(spec, profile, caption="o", hyper_path="Data/Extracts/o.hyper")
    broken = xml.replace(b"[sum:Sales:qk]</rows>", b"[sum:Revenue:qk]</rows>", 1)
    assert any("[sum:Revenue:qk] is not a column instance" in p
               for p in validate.reference_problems(broken))  # fmt: skip
    renamed = xml.replace(b'name="Total Sales"', b'name="Total Sale"', 1)
    assert validate.reference_problems(renamed)


def test_the_xsd_check_finds_schema_errors(sample):
    _, profile = sample
    spec = rules.build(profile, "ds-1", "orders.csv")
    xml, _, _ = twb.build_twb(spec, profile, caption="o", hyper_path="Data/Extracts/o.hyper")
    assert validate.xsd_problems(xml.replace(b'class="Text"', b'class="Sparkle"', 1))


def hyper_scalar(path, sql):
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,
                      parameters={"log_config": ""}) as hp:  # fmt: skip
        with Connection(hp.endpoint, path) as conn:
            return conn.execute_list_query(sql)


def test_the_extract_has_the_same_data_as_duckdb(sample, tmp_path):
    parquet, profile = sample
    copy = tmp_path / "data.parquet"
    copy.write_bytes(parquet.read_bytes())
    extract = build.ensure_extract(copy, profile)
    rows = hyper_scalar(
        extract,
        'SELECT COUNT(*), SUM("Sales"), COUNT("Discount"), MIN("Order Date"), '
        'COUNT(DISTINCT "Order ID") FROM "Extract"."Extract"',
    )[0]
    expected = duckdb.sql(
        f'SELECT count(*), sum(Sales), count(Discount), min("Order Date"), '
        f"count(DISTINCT \"Order ID\") FROM '{parquet}'"
    ).fetchall()[0]
    assert rows[0] == expected[0] and rows[2] == expected[2] and rows[4] == expected[4]
    assert rows[1] == pytest.approx(expected[1])
    assert str(rows[3]) == str(expected[3])
    types = hyper_scalar(
        extract,
        'SELECT "Order Date", "Quantity", "Sales" FROM "Extract"."Extract" LIMIT 1',
    )[0]
    assert type(types[1]) is int and type(types[2]) is float


def test_the_twbx_package(sample, tmp_path):
    parquet, profile = sample
    copy = tmp_path / "data.parquet"
    copy.write_bytes(parquet.read_bytes())
    spec = rules.build(profile, "ds-1", "orders.csv")
    out = build.build_twbx(spec, profile, copy, "sales: 2025/orders.csv", tmp_path / "o.twbx")
    with zipfile.ZipFile(out) as z:
        names = z.namelist()
        assert names == ["orders overview.twb", "Data/Extracts/orders.hyper"]
        twb_xml = z.read(names[0])
    assert b'dbname="Data/Extracts/orders.hyper"' in twb_xml
    assert validate.problems(twb_xml) == []


def test_safe_stem():
    assert build.safe_stem('Q1: "Sales"/West?') == "Q1 Sales West"
    assert build.safe_stem("...") == "Dashboard"


async def test_export_route(client, as_):
    from tests.helpers import SAMPLE_CSV

    files = {"file": ("orders.csv", SAMPLE_CSV.read_bytes(), "text/csv")}
    dash = (await client.post("/datasets", files=files, headers=as_("ana"))).json()["dashboard"]
    response = await client.post(f"/dashboards/{dash['id']}/export", headers=as_("ana"))
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/vnd.tableau.packaged-workbook"
    assert "AI%20dashboard.twbx" in response.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as z:
        assert z.namelist() == ["AI dashboard.twb", "Data/Extracts/orders.hyper"]
        assert validate.problems(z.read("AI dashboard.twb")) == []
    other = await client.post(f"/dashboards/{dash['id']}/export", headers=as_("bea"))
    assert other.status_code == 404


async def test_export_failure_is_a_clear_error(client, as_, monkeypatch):
    from tests.helpers import SAMPLE_CSV

    monkeypatch.setattr(validate, "problems", lambda xml: ["broken on purpose"])
    files = {"file": ("orders.csv", SAMPLE_CSV.read_bytes(), "text/csv")}
    dash = (await client.post("/datasets", files=files, headers=as_("ana"))).json()["dashboard"]
    response = await client.post(f"/dashboards/{dash['id']}/export", headers=as_("ana"))
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "export_failed"


@pytest.mark.parametrize("kind", ["json", "parquet"])
async def test_a_json_or_parquet_upload_exports_with_the_same_totals(client, as_, tmp_path, kind):
    """The same orders as JSON lines or Parquet: same dashboard total, a valid .twbx."""
    from tests.helpers import SAMPLE_CSV, sample_frame

    source = tmp_path / f"orders.{kind}"
    path = SAMPLE_CSV.as_posix()
    duckdb.sql(f"COPY (SELECT * FROM read_csv('{path}')) TO '{source.as_posix()}' "
               f"(FORMAT {'json' if kind == 'json' else 'parquet'})")  # fmt: skip
    files = {"file": (source.name, source.read_bytes(), "application/octet-stream")}
    made = await client.post("/datasets", files=files, headers=as_("ana"))
    assert made.status_code == 201, made.text
    dash = made.json()["dashboard"]
    assert dash["dataset"]["row_count"] == 600
    data = (await client.get(f"/dashboards/{dash['id']}/data", headers=as_("ana"))).json()
    first = next(iter(data["charts"].values()))["rows"][0]["y"]
    assert first == pytest.approx(sample_frame()["Sales"].sum())
    response = await client.post(f"/dashboards/{dash['id']}/export", headers=as_("ana"))
    assert response.status_code == 200, response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as z:
        twb_name = next(n for n in z.namelist() if n.endswith(".twb"))
        assert validate.problems(z.read(twb_name)) == []


def test_a_table_scrolls_instead_of_squeezing_its_rows(sample):
    _, profile = sample
    xml, names, _ = twb.build_twb(spec_with(profile, "table"), profile, caption="o",
                                  hyper_path="Data/Extracts/o.hyper")  # fmt: skip
    root = etree.fromstring(xml)
    zoom = {vp.get("name"): vp.find("zoom").get("type") for vp in root.iter("viewpoint")}
    table = next(c for c in spec_with(profile, "table").charts if c.type == "table")
    assert zoom[names[table.id]] == "fit-width"
    assert {z for n, z in zoom.items() if n != names[table.id]} == {"entire-view"}


def test_a_pie_is_sized_to_fill_its_zone(sample):
    _, profile = sample
    spec = spec_with(profile, "pie")
    pie = next(c for c in spec.charts if c.type == "pie")
    xml, _, _ = twb.build_twb(spec, profile, caption="o", hyper_path="Data/Extracts/o.hyper")
    sizes = [
        f.get("value") for f in etree.fromstring(xml).iter("format") if f.get("attr") == "size"
    ]
    assert sizes == [twb.pie_size(spec, pie)]

    def sized(**position):
        moved = pie.model_copy(update={"position": pie.position.model_copy(update=position)})
        others = [c for c in spec.charts if c.id != pie.id]
        tall = others[0].model_copy(update={"position": others[0].position.model_copy(
            update={"col": 0, "row": 12, "w": 12, "h": 4})})  # fmt: skip
        return twb.pie_size(spec.model_copy(update={"charts": [moved, tall]}), moved)

    # A 6 x 4 pie, 1200 px wide: 600 px less a 140 px legend wide, and as high as on screen
    # (4 rows of 80 px plus the 12 px gaps, 368 px, less 50 for its title): a 270 px pie (85% of
    # 318), the measured size 2.0.
    assert sized(col=0, row=0, w=6, h=4) == "2.00"
    # Measured points come back exactly.
    assert twb._size_for_diameter(230) == pytest.approx(1.7)
    assert twb._size_for_diameter(325) == pytest.approx(2.4)
    # A bigger zone gets a bigger pie; the narrow side decides; within bounds.
    assert float(sized(col=0, row=0, w=6, h=6)) > 2.0
    assert sized(col=0, row=0, w=12, h=12) == sized(col=0, row=0, w=10, h=12)
    assert sized(col=0, row=0, w=1, h=1) == "0.50"


def _layout(spec, profile):
    """The first dashboard, with paging off: these tests are about tiling one page."""
    page_px, twb.PAGE_PX = twb.PAGE_PX, 100_000
    try:
        xml, names, _ = twb.build_twb(
            spec, profile, caption="o", hyper_path="Data/Extracts/o.hyper"
        )
    finally:
        twb.PAGE_PX = page_px
    assert validate.problems(xml) == []
    dash = etree.fromstring(xml).find("dashboards/dashboard")
    return dash, names


def _area(dash):
    """The tiled charts: under the title bar and the filter cards, in zone 8999."""
    return next(z for z in dash.iter("zone") if z.get("id") == "8999").find("zone")


def _zones(zone):
    """A zone's own zones (not its zone-style)."""
    return [z for z in zone if z.tag == "zone"]


def _tree(zone):
    """A zone as nested tuples: ("vert"|"horz", [...]), a sheet name, or "empty"/"float:..."."""
    kind = zone.get("type-v2")
    if kind == "layout-flow":
        return (zone.get("param"), [_tree(z) for z in _zones(zone)])
    if kind == "empty":
        return "empty"
    if kind == "layout-basic":
        return ("basic", [_tree(z) for z in _zones(zone)])
    return ("float:" if zone.get("floating") else "") + zone.get("name")


def test_the_dashboard_fits_the_width_with_tiled_rows_and_columns(sample):
    _, profile = sample
    spec = no_trends(rules.build(profile, "ds-1", "orders.csv"))
    dash, names = _layout(spec, profile)
    # At least as tall as the preview draws it, growing with the window up to a full screen.
    rows = max(c.position.row + c.position.h for c in spec.charts)  # one page here
    tall = rows * twb.row_px(spec) + twb.TITLE_BAR_PX + (twb.CONTROLS_PX if spec.filters else 0)
    assert dict(dash.find("size").attrib) == {
        "maxheight": str(max(tall, 1080)),
        "maxwidth": "3840",
        "minheight": str(tall),
        "minwidth": "800",
        "sizing-mode": "range",
    }
    zones = list(dash.find("zones").iter("zone"))
    assert not any(z.get("floating") for z in zones)
    assert sorted(z.get("name") for z in zones if z.get("name") and not z.get("type-v2")) == (
        sorted(names.values())
    )
    # A KPI row of fixed height (2 grid rows of 80 px plus their 12 px gaps) above the chart
    # rows, which share the rest evenly; charts side by side share their row evenly.
    names_of = lambda zone: [_tree(z) for z in _zones(zone)]  # noqa: E731
    top = _area(dash)
    assert top.get("param") == "vert" and top.get("layout-strategy-id") is None
    kpis, charts = _zones(top)
    assert (kpis.get("is-fixed"), kpis.get("fixed-size")) == ("true", "184")
    assert kpis.get("layout-strategy-id") == "distribute-evenly" and len(names_of(kpis)) == 3
    assert charts.get("layout-strategy-id") == "distribute-evenly"
    assert all(r.get("layout-strategy-id") == "distribute-evenly" for r in _zones(charts))
    # Zone boxes match the grid: every chart's share of width and height.
    rows = max(c.position.row + c.position.h for c in spec.charts)
    by_name = {z.get("name"): z for z in zones if z.get("name") and not z.get("type-v2")}
    for chart in spec.charts:
        z, p = by_name[names[chart.id]], chart.position
        assert int(z.get("w")) == round(p.w * 100_000 / 12)
        top = int(next(z for z in zones if z.get("id") == "8999").get("y"))  # under the title
        assert int(z.get("y")) == top + round(p.row * (100_000 - top) / rows)


def _placed(spec, *boxes):
    charts = [
        c.model_copy(update={"position": c.position.model_copy(
            update=dict(zip(("col", "row", "w", "h"), box, strict=True)))})
        for c, box in zip(spec.charts, boxes, strict=False)
    ]  # fmt: skip
    return spec.model_copy(update={"charts": charts[: len(boxes)]})


def test_gaps_become_blank_zones(sample):
    _, profile = sample
    base = no_trends(rules.build(profile, "ds-1", "orders.csv"))
    spec = _placed(base, (0, 0, 4, 2), (8, 0, 4, 2), (0, 2, 12, 4))
    dash, names = _layout(spec, profile)
    a, b, c = (names[ch.id] for ch in spec.charts)
    assert _tree(_area(dash)) == ("vert", [("horz", [a, "empty", b]), c])
    # Unequal parts: the 2-row band keeps 184 px (2 x 92); the 4-column parts share the row evenly.
    top = _area(dash)
    band = _zones(top)[0]
    assert (band.get("is-fixed"), band.get("fixed-size")) == ("true", "184")
    assert band.get("layout-strategy-id") == "distribute-evenly"


def test_a_narrow_chart_keeps_its_width_beside_a_wide_one(sample):
    _, profile = sample
    base = no_trends(rules.build(profile, "ds-1", "orders.csv"))
    spec = _placed(base, (0, 0, 4, 4), (4, 0, 8, 4), (0, 4, 6, 4), (6, 4, 6, 4), (0, 8, 12, 4))
    dash, names = _layout(spec, profile)
    a, b, c, d, e = (names[ch.id] for ch in spec.charts)
    top = _area(dash)
    # Three 4-row bands: equal, so even.
    assert top.get("layout-strategy-id") == "distribute-evenly"
    assert _tree(top) == ("vert", [("horz", [a, b]), ("horz", [c, d]), e])
    narrow = next(z for z in dash.find("zones").iter("zone") if z.get("name") == a)
    assert (narrow.get("is-fixed"), narrow.get("fixed-size")) == ("true", "400")
    assert _zones(top)[0].get("layout-strategy-id") is None  # 4 + 8: not even
    assert top[1].get("layout-strategy-id") == "distribute-evenly"


def test_charts_that_cannot_be_cut_into_rows_and_columns_float(sample):
    _, profile = sample
    base = rules.build(profile, "ds-1", "orders.csv")
    # A pinwheel: no straight line crosses the whole area between charts.
    spec = _placed(base, (0, 0, 8, 2), (8, 0, 4, 4), (4, 4, 8, 2), (0, 2, 4, 4), (4, 2, 4, 2))
    dash, names = _layout(spec, profile)
    tree = _tree(_area(dash))
    assert tree[0] == "basic"
    assert sorted(tree[1]) == sorted("float:" + names[c.id] for c in spec.charts)


@pytest.mark.parametrize(
    ("chart_type", "legend"),
    [("bar_stacked", "none:Region:nk"), ("line", "none:Category:nk"), ("pie", "none:Region:nk"),
     ("heatmap", "sum:Sales:qk"), ("bar", None), ("map", None), ("table", None)],
)  # fmt: skip
def test_color_legends_sit_where_the_preview_shows_them(sample, chart_type, legend):
    _, profile = sample
    spec = spec_with(profile, chart_type)
    chart = next(c for c in spec.charts if c.type == chart_type)
    xml, names, _ = twb.build_twb(spec, profile, caption="o", hyper_path="Data/Extracts/o.hyper")
    assert validate.problems(xml) == []
    legends = [z for z in main_zones(etree.fromstring(xml)) if z.get("type-v2") == "color"]
    if legend is None:
        assert [z.get("name") for z in legends] == []
        return
    (zone,) = legends
    assert zone.get("name") == names[chart.id] and zone.get("param").endswith(f".[{legend}]")
    assert (zone.get("is-fixed"), zone.get("fixed-size")) == ("true", str(twb.LEGEND_PX))
    pair = zone.getparent()
    assert pair.get("param") == "horz" and [z.get("type-v2") for z in _zones(pair)] == [
        None,
        "color",
    ]


def test_the_heatmap_uses_the_previews_color_ramp(sample):
    _, profile = sample
    xml, _, _ = twb.build_twb(spec_with(profile, "heatmap"), profile, caption="o",
                              hyper_path="Data/Extracts/o.hyper")  # fmt: skip
    ramp = next(e for e in etree.fromstring(xml).iter("encoding") if e.get("attr") == "color")
    assert ramp.get("type") == "custom-interpolated" and ramp.get("field").endswith("sum:Sales:qk]")
    assert tuple(c.text for c in ramp.find("color-palette")) == twb.HEAT_RAMP
    preview = (Path(__file__).parents[2] / "frontend/src/types.ts").read_text("utf-8")  # THEMES
    assert all(color in preview for color in twb.HEAT_RAMP)


def test_a_tall_dashboard_is_cut_into_pages_between_rows_of_charts(sample):
    _, profile = sample
    base = no_trends(rules.build(profile, "ds-1", "orders.csv"))
    kpi = next(c for c in base.charts if c.type == "kpi")
    bar = next(c for c in base.charts if c.type != "kpi")

    def at(chart, cid, row, h, col=0, w=12):
        pos = chart.position.model_copy(update={"col": col, "row": row, "w": w, "h": h})
        return chart.model_copy(update={"id": cid, "title": cid, "position": pos})

    # 92 px a row (80 + 12 gap), 760 px a page: at most 8 rows. KPIs (2 rows) and two 4-row
    # bands (rows 2-9) can't all fit; the cut falls between the charts, never through one.
    spec = base.model_copy(update={"charts": [
        at(kpi, "k", 0, 2, w=3), at(bar, "a", 2, 4, w=6), at(bar, "b", 2, 4, col=6, w=6),
        at(bar, "c", 6, 4), at(bar, "d", 10, 4), at(bar, "tall", 14, 10),
    ]})  # fmt: skip
    assert twb.pages(spec) == [(0, 6), (6, 14), (14, 24)]
    xml, names, first = twb.build_twb(
        spec, profile, caption="o", hyper_path="Data/Extracts/o.hyper"
    )
    assert validate.problems(xml) == []
    root = etree.fromstring(xml)
    dashes = root.findall("dashboards/dashboard")
    title = spec.title
    assert [d.get("name") for d in dashes] == [title, f"{title} (2)", f"{title} (3)"]
    assert first == title
    on = [
        sorted(z.get("name") for z in d.find("zones").iter("zone") if z.get("name")) for d in dashes
    ]
    assert on == [["a", "b", "k"], ["c", "d"], ["tall"]]
    # Each page is at least as tall as its rows in the preview and grows to fill the window,
    # so a short page leaves no empty space below it (found end to end); each has its own tab.
    heights = [int(d.find("size").get("minheight")) for d in dashes]
    assert heights == [
        (end - start) * twb.row_px(spec) + twb.TITLE_BAR_PX for start, end in twb.pages(spec)
    ]
    assert all(d.find("size").get("sizing-mode") == "range" for d in dashes)
    assert all(
        int(d.find("size").get("maxheight")) == max(h, 1080)
        for d, h in zip(dashes, heights, strict=True)
    )
    tabs = [w.get("name") for w in root.iterfind("windows/window") if w.get("class") == "dashboard"]
    assert tabs == [d.get("name") for d in dashes]
    # Numbers group the US way whatever the computer's locale; chart titles are bold and small,
    # a number card's name small and grey above its number.
    assert root.get("locale") == "en_US"
    title = "layout-options/title/formatted-text/run"
    sheets = list(root.iterfind("worksheets/worksheet"))
    is_card = lambda ws: ws.find("table/panes/pane/mark").get("class") == "Text"  # noqa: E731
    run = next(ws.find(title) for ws in sheets if not is_card(ws))
    assert (run.get("bold"), run.get("fontsize"), run.get("fontname")) == ("true", "11", twb.FONT)
    card = next(ws.find(title) for ws in sheets if is_card(ws))
    assert (card.get("bold"), card.get("fontcolor")) == (None, twb.MUTED["light"])


def test_a_sorted_table_with_two_categories_sorts_on_one_field(sample):
    # Found in Tableau Desktop: the sort named "(Region / Country)", the table's nested rows,
    # and Tableau refused the workbook with "Qualified Name Parse Error".
    _, profile = sample
    spec = spec_with(profile, "table")
    table = next(c for c in spec.charts if c.type == "table")
    sorted_table = table.model_copy(update={"sort": Sort(by="y", dir="desc")})
    spec = spec.model_copy(update={
        "charts": [sorted_table if c.id == table.id else c for c in spec.charts]})  # fmt: skip
    xml, _, _ = twb.build_twb(spec, profile, caption="o", hyper_path="Data/Extracts/o.hyper")
    assert validate.problems(xml) == []
    sorts = [e.get("column") for e in etree.fromstring(xml).iter("computed-sort")]
    assert len(sorts) == 1 and " / " not in sorts[0] and "Region" in sorts[0]


def test_the_format_check_refuses_a_sort_on_two_fields(sample):
    _, profile = sample
    xml, _, _ = twb.build_twb(spec_with(profile, "bar"), profile, caption="o",
                              hyper_path="Data/Extracts/o.hyper")  # fmt: skip
    root = etree.fromstring(xml)
    sort = next(root.iter("computed-sort"))
    sort.set("column", f"({sort.get('column')} / {sort.get('column')})")
    assert any("is not one field" in p for p in validate.reference_problems(etree.tostring(root)))


async def test_a_fix_to_the_writer_reaches_a_version_already_downloaded(
    client, as_, tmp_path, monkeypatch
):
    # Workbooks are stored per version. Found live: after a writer fix was deployed, an old
    # version still downloaded the broken workbook stored before the fix.
    from tests.helpers import SAMPLE_CSV

    files = {"file": ("orders.csv", SAMPLE_CSV.read_bytes(), "text/csv")}
    dash = (await client.post("/datasets", files=files, headers=as_("ana"))).json()["dashboard"]
    assert (await client.post(f"/dashboards/{dash['id']}/export", headers=as_("ana"))).is_success
    stored = sorted(p.name for p in (tmp_path / "storage").rglob("*.twbx"))
    assert stored == [f"v1-{build.WRITER_ID}.twbx"]

    monkeypatch.setattr(build, "WRITER_ID", "a-newer-one")
    again = await client.post(f"/dashboards/{dash['id']}/export", headers=as_("ana"))
    assert again.is_success
    stored = sorted(p.name for p in (tmp_path / "storage").rglob("*.twbx"))
    assert stored == ["v1-a-newer-one.twbx"]


def test_short_numbers_read_at_a_glance():
    # Tableau's own way of writing thousands, millions and billions (#,##0,,.0M).
    assert twb.short_format(204_114, {}) == "n#,##0,.0K;-#,##0,.0K"
    assert twb.short_format(-2_500_000, {}) == "n#,##0,,.0M;-#,##0,,.0M"
    assert twb.short_format(3e9, {}) == "n#,##0,,,.0B;-#,##0,,,.0B"
    # Small numbers and percents keep their own format.
    assert twb.short_format(9_999, {}) is None
    assert twb.short_format(250_000, {"format": "percent"}) is None
    assert twb.short_format(None, {}) is None


def test_the_designed_look(sample):
    """Rounded cards on a grey page under a title bar, no chart lines, values on the bars."""
    _, profile = sample
    spec = rules.build(profile, "ds-1", "orders.csv")
    xml, names, _ = twb.build_twb(spec, profile, caption="orders", hyper_path="x.hyper")
    assert validate.problems(xml) == []
    root = etree.fromstring(xml)
    # Rounded corners need Tableau's feature flag: without it Tableau 2026.3 refused the file
    # ("value 'corner-radius' not in enumeration"), found opening it.
    features = [f.tag for f in root.find("document-format-change-manifest")]
    assert "_.fcp.DashboardRoundedCorners.true...DashboardRoundedCorners" in features
    dash = root.find("dashboards/dashboard")
    page = dash.find("style/style-rule[@element='table']/format")
    assert page.get("value") == twb.CARD_COLORS["light"][0]
    runs = dash.findall("layout-options/title/formatted-text/run")
    assert [r.text for r in runs] == [spec.title, "   orders"]
    bar = next(z for z in dash.iter("zone") if z.get("type-v2") == "title")
    assert bar.get("fixed-size") == str(twb.TITLE_BAR_PX)
    # Every chart sits on a card: its own zone, or the pair with its legend or trend.
    zones = list(main_zones(root))  # every page's
    looks = {
        f.get("attr"): f.get("value")
        for z in zones
        if (st := z.find("zone-style")) is not None and z.get("type-v2") != "title"
        for f in st
    }
    assert looks == {
        "background-color": "#ffffff", "border-style": "none", "border-width": "0",
        "corner-radius": "12", "margin": "6", "padding": "12",
    }  # fmt: skip
    carded = {
        z.get("name") or next(c.get("name") for c in z.iter("zone") if c.get("name"))
        for z in zones
        if z.find("zone-style") is not None and z.get("type-v2") != "title"
    }
    assert carded == set(names.values())
    for ws in root.iterfind("worksheets/worksheet"):
        rules_ = {r.get("element"): r for r in ws.iterfind("table/style/style-rule")}
        for element in ("gridline", "zeroline", "table-div"):
            offs = {(f.get("scope"), f.get("value")) for f in rules_[element]
                    if f.get("attr") == "line-visibility"}  # fmt: skip
            assert offs == {("rows", "off"), ("cols", "off")}, (ws.get("name"), element)
        font = rules_["worksheet"].find("format[@attr='font-family']")
        assert font.get("value") == twb.FONT
    bars = [
        ws for ws in root.iterfind("worksheets/worksheet")
        if ws.find("table/panes/pane/mark").get("class") == "Bar"
        and ws.find("table/panes/pane/encodings/color") is None
    ]  # fmt: skip
    for ws in bars:
        shows = ws.find("table/panes/pane/style/style-rule/format[@attr='mark-labels-show']")
        assert shows is not None and shows.get("value") == "true"


def test_a_big_number_card_is_shortened(sample, tmp_path):
    parquet, profile = sample
    copy = tmp_path / "data.parquet"
    copy.write_bytes(parquet.read_bytes())
    spec = rules.build(profile, "ds-1", "orders.csv")
    files = [build.DataFile(FIRST_SOURCE, profile, copy, "orders.csv")]
    numbers = build.card_numbers(spec, files)
    cards = [c for c in spec.charts if c.type == "kpi"]
    assert cards and set(numbers) == {c.id for c in cards}
    con = duckdb.connect()
    for card in cards:
        agg = {"sum": "sum", "avg": "avg", "count": "count", "min": "min", "max": "max"}
        if card.y.agg not in agg:
            continue
        want = con.execute(
            f'SELECT {agg[card.y.agg]}("{card.y.field}") FROM read_parquet(?)', [str(copy)]
        ).fetchone()[0]
        assert numbers[card.id] == pytest.approx(float(want))
    xml, names, _ = twb.build_twb(spec, profile, caption="o", hyper_path="x.hyper",
                                  numbers={cards[0].id: 204_114.0})  # fmt: skip
    ws = etree.fromstring(xml).find(f"worksheets/worksheet[@name='{names[cards[0].id]}']")
    fmt = ws.find("table/style/style-rule[@element='cell']/format[@attr='text-format']")
    assert fmt.get("value") == "n#,##0,.0K;-#,##0,.0K"
    assert validate.problems(xml) == []
