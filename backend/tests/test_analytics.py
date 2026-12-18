"""Reference lines, table calculations, a second axis, tooltips, parameters, LOD and the
workbook's cards, phone layout and story (docs/spec.md section 5.8)."""

from __future__ import annotations

import pytest
from lxml import etree

from app.tableau_builder import fields, formula, ops, query
from app.tableau_builder.profile import profile_calc
from app.tableau_builder.spec import Spec
from app.tableau_builder.tableau import twb, validate
from tests.helpers import sample_frame, sample_parquet


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    return sample_parquet(tmp_path_factory.mktemp("analytics"))


PARAMS = [
    {"name": "Growth", "type": "number", "value": 0.1, "min": 0, "max": 1, "step": 0.05},
    {"name": "Target", "type": "number", "value": 50000},
    {"name": "View", "type": "text", "value": "All", "values": ["All", "Top"]},
]


def calc(path, profile, name, text, params=None):
    cols = {c["name"]: c for c in profile["columns"]}
    compiled = formula.compile_formula(text, cols, params)
    return {"name": name, "formula": compiled.tableau,
            "column": profile_calc(path, name, compiled.sql)}  # fmt: skip


def full_spec(path, profile) -> Spec:
    growth = {"Growth": ("number", 0.1)}
    calcs = [
        calc(path, profile, "Order profitable", "{FIXED [Order ID] : SUM([Profit])} > 0"),
        calc(path, profile, "Forecast", "[Sales] * (1 + [Parameters].[Growth])", growth),
        calc(path, profile, "Size band", "FLOOR([Sales] / 500) * 500"),
    ]
    charts = [
        {"id": "c1", "title": "Share by region", "type": "bar", "x": {"field": "Region"},
         "y": {"field": "Sales", "agg": "sum"}, "calc": "pct_total",
         "lines": [{"kind": "average"}, {"kind": "constant", "value": 0.3, "label": "Goal"}],
         "tooltip": ["Profit", "Quantity"], "position": {"col": 0, "row": 0, "w": 6, "h": 4}},
        {"id": "c2", "title": "Sales and profit", "type": "bar", "x": {"field": "Category"},
         "y": {"field": "Sales", "agg": "sum"}, "y2": {"field": "Profit", "agg": "sum"},
         "lines": [{"kind": "parameter", "parameter": "Target"}, {"kind": "quartiles"}],
         "position": {"col": 6, "row": 0, "w": 6, "h": 4}},
        {"id": "c3", "title": "Running sales", "type": "line",
         "x": {"field": "Order Date", "date_part": "month"},
         "y": {"field": "Sales", "agg": "sum"}, "calc": "running_total",
         "position": {"col": 0, "row": 4, "w": 6, "h": 4}},
        {"id": "c4", "title": "Rank by category", "type": "bar_horizontal",
         "x": {"field": "Category"}, "y": {"field": "Profit", "agg": "sum"}, "calc": "rank",
         "position": {"col": 6, "row": 4, "w": 6, "h": 4}},
        {"id": "c5", "title": "Forecast", "type": "kpi", "y": {"field": "Forecast", "agg": "sum"},
         "page": "p2", "position": {"col": 0, "row": 0, "w": 3, "h": 2}},
        {"id": "c6", "title": "Change by month", "type": "line",
         "x": {"field": "Order Date", "date_part": "month"},
         "y": {"field": "Sales", "agg": "sum"}, "calc": "pct_diff", "page": "p2",
         "position": {"col": 3, "row": 0, "w": 9, "h": 4}},
    ]  # fmt: skip
    filters = [
        {"id": "f1", "field": "Region", "op": "not_in", "values": ["South"], "control": "multi"},
        {"id": "f2", "field": "Sales", "op": "between", "min": 0, "max": 5000,
         "control": "slider"},
    ]  # fmt: skip
    return Spec.model_validate({
        "title": "Analytics", "dataset_id": "ds-a", "charts": charts, "filters": filters,
        "calcs": calcs, "parameters": PARAMS,
        "pages": [{"id": "p1", "name": "Overview"}, {"id": "p2", "name": "Forecast"}],
        "story": {"title": "The story", "points": [
            {"page": "p1", "caption": "West sells most."},
            {"page": "p2", "caption": "Sales keep growing."}]},
    })  # fmt: skip


def frame_without_south():
    df = sample_frame()
    return df[(df["Region"] != "South") & df["Sales"].between(0, 5000)]


# ---- Formulas -------------------------------------------------------------------------------


def test_formulas_read_parameters_lod_case_and_floor(sample):
    path, profile = sample
    cols = {c["name"]: c for c in profile["columns"]}
    params = {"Growth": ("number", 0.1), "View": ("text", "All")}
    lod = formula.compile_formula("{FIXED [Region] : SUM([Sales])}", cols)
    assert lod.tableau == "{FIXED [Region] : SUM([Sales])}" and lod.type == "number"
    grow = formula.compile_formula("[Sales] * (1 + [Parameters].[Growth])", cols, params)
    assert grow.tableau == "([Sales] * (1 + [Parameters].[Growth]))"
    case = formula.compile_formula(
        "CASE [Region] WHEN 'East' THEN 'Coast' WHEN 'West' THEN 'Coast' ELSE 'Inland' END", cols
    )
    assert case.type == "text" and case.tableau.startswith("IF ([Region] = 'East')")
    assert formula.compile_formula("FLOOR([Sales] / 100)", cols).type == "integer"
    with pytest.raises(formula.FormulaError, match="no parameter"):
        formula.compile_formula("[Sales] * [Parameters].[Nope]", cols, params)
    with pytest.raises(formula.FormulaError, match="starts with FIXED"):
        formula.compile_formula("{INCLUDE [Region] : SUM([Sales])}", cols)
    # The LOD's values: every row gets its region's total, as Tableau's FIXED.
    column = profile_calc(path, "Region total", lod.sql)
    totals = sample_frame().groupby("Region")["Sales"].sum()
    assert column["max"] == pytest.approx(totals.max(), rel=1e-9)
    assert column["min"] == pytest.approx(totals.min(), rel=1e-9)


# ---- Checks ---------------------------------------------------------------------------------


def test_the_full_spec_is_valid_and_bad_extras_are_refused(sample):
    path, profile = sample
    spec = full_spec(path, profile)
    assert ops.check_spec(spec, profile) == []
    bad = spec.model_copy(deep=True)
    bad.charts[0].lines.append(
        bad.charts[0].lines[0].model_copy(update={"kind": "parameter", "parameter": "View"})
    )
    bad.charts[3].y2 = bad.charts[1].y2
    bad.charts[0].tooltip = ["Region"]
    bad.filters[0].control = "slider"
    said = " | ".join(ops.check_spec(bad, profile))
    assert "a line sits at a number parameter" in said
    assert "only bar, line and area charts take a second axis" in said
    assert "the tooltip adds measures; 'Region' isn't one" in said
    assert "a slider shows a range (between) filter" in said


def test_parameter_ops_change_values_and_refuse_removing_a_used_one(sample):
    path, profile = sample
    spec = full_spec(path, profile)
    parsed, _ = ops.parse_ops([{"op": "set_parameter", "name": "Growth", "value": 0.5}])
    new, problems = ops.apply(spec, parsed, profile)
    assert problems == [] and new.parameter("Growth").value == 0.5
    parsed, _ = ops.parse_ops([{"op": "set_parameter", "name": "Growth", "value": 2}])
    assert "outside min and max" in " ".join(ops.apply(spec, parsed, profile)[1])
    parsed, _ = ops.parse_ops([{"op": "remove_parameter", "name": "Growth"}])
    assert "used by Forecast" in " ".join(ops.apply(spec, parsed, profile)[1])
    parsed, _ = ops.parse_ops([{"op": "set_chart_options", "chart_id": "c1", "calc": "none",
                                "y2": None}])  # fmt: skip
    new, problems = ops.apply(spec, parsed, profile)
    assert problems == [] and new.charts[0].calc is None and new.charts[0].lines


# ---- Numbers ----------------------------------------------------------------------------------


def test_table_calcs_lines_y2_and_tooltips_match_an_independent_count(sample):
    path, profile = sample
    spec = full_spec(path, profile)
    data = query.dashboard_data(spec, profile, path)
    df = frame_without_south()

    share = data["c1"]["rows"]
    by_region = df.groupby("Region")["Sales"].sum()
    for row in share:
        assert row["y"] == pytest.approx(by_region[row["x"]] / by_region.sum())
        assert row["base"] == pytest.approx(by_region[row["x"]])
        assert row["t0"] == pytest.approx(df[df["Region"] == row["x"]]["Profit"].sum())
    ys = [r["y"] for r in share]
    lines = data["c1"]["lines"]
    assert lines[0]["values"] == [pytest.approx(sum(ys) / len(ys))]
    assert lines[1] == {"kind": "constant", "label": "Goal", "values": [0.3]}

    both = data["c2"]["rows"]
    for row in both:
        assert row["y2"] == pytest.approx(df[df["Category"] == row["x"]]["Profit"].sum())
    assert data["c2"]["lines"][0]["values"] == [50000.0]
    assert len(data["c2"]["lines"][1]["values"]) == 3

    monthly = df.groupby(df["Order Date"].dt.to_period("M"))["Sales"].sum().sort_index()
    running = [r["y"] for r in data["c3"]["rows"]]
    assert running == pytest.approx(list(monthly.cumsum()))

    ranks = {r["x"]: r["y"] for r in data["c4"]["rows"]}
    expected = df.groupby("Category")["Profit"].sum().rank(ascending=False, method="min")
    assert ranks == {k: int(v) for k, v in expected.items()}

    changes = [r["y"] for r in data["c6"]["rows"]]
    assert changes[0] is None
    assert changes[1] == pytest.approx((monthly.iloc[1] - monthly.iloc[0]) / abs(monthly.iloc[0]))

    forecast = data["c5"]["rows"][0]["y"]
    assert forecast == pytest.approx(df["Sales"].sum() * 1.1)


def test_a_parameter_change_moves_the_numbers(sample):
    path, profile = sample
    spec = full_spec(path, profile)
    parsed, _ = ops.parse_ops([{"op": "set_parameter", "name": "Growth", "value": 0.5}])
    new, _ = ops.apply(spec, parsed, profile)
    shown = fields.effective(new, profile)["s1"]
    assert next(c for c in shown["columns"] if c["name"] == "Forecast")["sql"].count("0.5")
    forecast = query.dashboard_data(new, profile, path)["c5"]["rows"][0]["y"]
    assert forecast == pytest.approx(frame_without_south()["Sales"].sum() * 1.5)


# ---- Workbook ---------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def workbook(sample):
    path, profile = sample
    xml, names, _ = twb.build_twb(full_spec(path, profile), profile, caption="orders",
                                  hyper_path="Data/Extracts/orders.hyper")  # fmt: skip
    return xml, names, etree.fromstring(xml)


def test_the_workbook_passes_the_format_and_reference_checks(workbook):
    xml, _, _ = workbook
    assert validate.problems(xml) == []


def test_the_workbook_writes_each_feature_as_tableau_does(workbook):
    _, names, root = workbook
    params = root.find("./datasources/datasource[@name='Parameters']")
    assert [c.get("caption") for c in params.findall("column")] == ["Growth", "Target", "View"]
    growth = params.find("column[@caption='Growth']")
    assert growth.get("param-domain-type") == "range" and growth.find("range").get("max") == "1.0"
    assert params.find("column[@caption='View']/members") is not None

    share = root.find(f".//worksheet[@name='{names['c1']}']")
    tc = share.find(".//column-instance/table-calc")
    assert tc.get("type") == "PctTotal" and tc.get("ordering-type") == "Field"
    assert tc.get("ordering-field").endswith("[none:Region:nk]")
    lines = share.findall(".//pane/reference-line")
    assert [x.get("formula") for x in lines] == ["average", "constant"]
    assert lines[1].get("value") == "0.3" and lines[1].get("label") == "Goal <Value>"
    assert len(share.findall(".//encodings/tooltip")) == 2

    dual = root.find(f".//worksheet[@name='{names['c2']}']")
    assert dual.findtext("./table/rows").startswith("(") and " + " in dual.findtext("./table/rows")
    assert [p.get("id") for p in dual.findall("./table/panes/pane")] == [None, "1", "2"]
    assert dual.find(".//style-rule[@element='axis']/encoding").get("fold") == "true"
    param_line = dual.find(".//reference-line[@formula='average']")
    assert param_line.get("value-column") == "[Parameters].[Target]"
    assert dual.find(".//view/datasource-dependencies[@datasource='Parameters']") is not None

    groups = {f.get("filter-group") for f in root.iter("filter")
              if "Region" in f.get("column", "")}  # fmt: skip
    assert len(groups) == 1 and groups != {None}

    overview = root.find("./dashboards/dashboard[@name='Overview']")
    cards = [z for z in overview.find("zones").iter("zone")
             if z.get("type-v2") in ("filter", "paramctrl")]  # fmt: skip
    assert [z.get("type-v2") for z in cards] == ["filter", "filter", "paramctrl", "paramctrl",
                                                 "paramctrl"]  # fmt: skip
    assert cards[0].get("mode") == "checkdropdown" and cards[2].get("mode") == "slider"
    assert cards[4].get("mode") == "compact"
    phone = overview.find("./devicelayouts/devicelayout[@name='Phone']")
    shown = [z.get("name") for z in phone.iter("zone") if z.get("name")]
    assert names["c1"] in shown and names["c4"] in shown

    story = root.find("./dashboards/dashboard[@type='storyboard']")
    points = story.findall(".//story-point")
    # The forecast page's tab is "Forecast (2)": the Forecast card's sheet has its name.
    assert [(p.get("captured-sheet"), p.get("caption")) for p in points] == [
        ("Overview", "West sells most."), ("Forecast (2)", "Sales keep growing.")]  # fmt: skip
    tabs = {d.get("name") for d in root.findall("./dashboards/dashboard")}
    assert all(p.get("captured-sheet") in tabs for p in points)
    assert root.find(f"./windows/window[@name='{story.get('name')}']") is not None


def test_what_tableau_desktop_needed_to_open_it(workbook):
    """Learned by opening this workbook in Tableau Desktop 2026.3 (18 Dec 2026)."""
    xml, names, root = workbook
    # The phone layout without auto-generated: the 18.1 format refuses it (error D2E8DA72).
    assert all(d.get("auto-generated") is None for d in root.iter("devicelayout"))
    bad = xml.replace(b"<devicelayout ", b'<devicelayout auto-generated="true" ', 1)
    assert "devicelayout can't carry auto-generated" in validate.problems(bad)
    # Percent difference compares each mark with the one before, as Tableau writes it.
    change = root.find(f".//worksheet[@name='{names['c6']}']//table-calc[@type='PctDiff']")
    assert change.findtext("address/value") == "-1"
    # The charts sit under the strip of cards, not behind it.
    overview = root.find("./dashboards/dashboard[@name='Overview']")
    strip = overview.find(".//zone[@id='9001']")
    top = int(strip.get("h"))
    sheets = [
        z for z in overview.find("zones").iter("zone") if z.get("name") and not z.get("type-v2")
    ]
    assert sheets and all(int(z.get("y")) >= top for z in sheets)
    assert max(int(z.get("y")) + int(z.get("h")) for z in sheets) <= 100_001
