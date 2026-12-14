"""The Tableau writer (docs/spec.md section 8): every chart type passes the official 2026.1
XSD and the reference check, and the extract carries exactly the data DuckDB reads."""

from __future__ import annotations

import io
import zipfile

import duckdb
import pytest
from lxml import etree
from tableauhyperapi import Connection, HyperProcess, Telemetry

from app.tableau_builder import ops, rules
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
    assert [z.get("name") for z in root.iter("zone") if z.get("name")] == list(names.values())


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
    # 6 x 4 grid cells: 270 px under the title -> 1.70 (checked in Tableau 2026.3).
    assert twb.pie_size(spec, pie.model_copy(update={"position": pie.position})) == "1.70"
    # A bigger zone gets a bigger pie, within bounds; the narrow side decides.
    big = pie.model_copy(update={"position": pie.position.model_copy(update={"w": 12, "h": 8})})
    tiny = pie.model_copy(update={"position": pie.position.model_copy(update={"w": 1, "h": 1})})
    assert float(twb.pie_size(spec, big)) > 1.70
    assert twb.pie_size(spec, tiny) == "0.50"
