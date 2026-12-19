"""Layouts and themes (docs/spec.md section 5.6): the workbook carries the preview's layout and
colors. The preview's palettes are read from the screen's own source, so a color changed on one
side only fails here."""

from __future__ import annotations

import json
import re

import pytest
from lxml import etree

from app.tableau_builder import layouts, ops, rules
from app.tableau_builder.spec import BACKGROUNDS, PALETTES, RAMPS, TITLE_SIZES
from app.tableau_builder.tableau import twb, validate
from tests.conftest import BACKEND, ORG_B
from tests.helpers import SAMPLE_CSV, sample_parquet
from tests.test_tableau import no_trends

TYPES_TS = BACKEND.parent / "frontend" / "src" / "types.ts"


@pytest.fixture(scope="module")
def profile(tmp_path_factory):
    return sample_parquet(tmp_path_factory.mktemp("design"))[1]


def hexes(text: str) -> list[str]:
    return re.findall(r'"(#[0-9a-fA-F]{6})"', text)


def test_the_preview_and_the_workbook_have_the_same_theme_colors():
    source = TYPES_TS.read_text(encoding="utf-8")
    themes = {
        name: (hexes(colors), tuple(hexes(ramp)))
        for name, colors, ramp in re.findall(
            r"^\s+(\w+): \{ label: \"[^\"]+\", colors: \[([^\]]+)\], ramp: \[([^\]]+)\] \},$",
            source, re.M,
        )
    }  # fmt: skip
    assert themes == {name: (PALETTES[name], RAMPS[name]) for name in PALETTES}
    back = re.search(r"export const BACKGROUNDS = \{ light: \[([^\]]+)\], dark: \[([^\]]+)\] \}",
                     source)  # fmt: skip
    assert back and (tuple(hexes(back[1])), tuple(hexes(back[2]))) == (
        BACKGROUNDS["light"], BACKGROUNDS["dark"]
    )  # fmt: skip
    sizes = re.search(r"export const TITLE_SIZES = (\{[^}]+\})", source)
    assert sizes and json.loads(re.sub(r"(\w+):", r'"\1":', sizes[1])) == TITLE_SIZES


def designed(profile, *raw):
    spec = no_trends(rules.build(profile, "ds-1", "orders.csv"))
    extra = [
        {"op": "add_chart", "chart": {"title": "By region and category", "type": "bar_stacked",
         "x": {"field": "Region"}, "y": {"field": "Sales", "agg": "sum"},
         "color": {"field": "Category"}}},
        {"op": "add_chart", "chart": {"title": "Heat", "type": "heatmap", "x": {"field": "Region"},
         "y": {"field": "Sales", "agg": "sum"}, "color": {"field": "Category"}}},
    ]  # fmt: skip
    parsed, problems = ops.parse_ops([*extra, *raw])
    assert problems == []
    spec, problems = ops.apply(spec, parsed, profile)
    assert problems == [], problems
    return spec


@pytest.mark.parametrize("layout", layouts.LAYOUTS)
def test_every_layout_places_every_chart_without_overlap(profile, layout):
    spec = designed(profile, {"op": "set_layout", "layout": layout})  # apply checks the layout
    assert all(c.position is not None for c in spec.charts)
    kpis = [c.position for c in spec.charts if c.type == "kpi"]
    if layout == "kpi_side":
        assert {p.col for p in kpis} == {0} and all(p.w == 3 for p in kpis)
    else:
        assert {p.row for p in kpis} == {0}


def _zones(xml: bytes) -> dict[str, dict[str, int]]:
    """Every sheet's box (in 1/100000 of its dashboard page), by sheet name: its zone and, at
    its right, its color legend, as the preview's chart box holds both."""
    out = {}
    for dash in etree.fromstring(xml).iter("dashboard"):
        for z in dash.find("zones").iter("zone"):
            name, kind = z.get("name"), z.get("type-v2")
            if name and not kind:
                out[name] = {k: int(z.get(k)) for k in ("x", "y", "w", "h")} | {
                    "page": dash.get("name")
                }
            elif name and kind == "color":
                out[name]["w"] += int(z.get("w"))
    return out


def test_the_workbook_carries_the_dashboards_layout_and_theme(profile):
    theme = {"palette": "ocean", "background": "dark", "font_size": "large"}
    spec = designed(
        profile,
        {"op": "set_layout", "layout": "hero"},
        {"op": "set_theme", "theme": theme},
    )
    xml, names, _ = twb.build_twb(spec, profile, caption="o", hyper_path="Data/Extracts/o.hyper")
    assert validate.problems(xml) == []
    root = etree.fromstring(xml)
    sheet = {c.id: root.find(f"worksheets/worksheet[@name='{names[c.id]}']") for c in spec.charts}
    by_type = {c.type: c for c in reversed(spec.charts)}

    # Colors: a category on color takes the theme's palette in order, a measure its ramp, one
    # color the theme's first; the preview draws the same (frontend paletteOf, rampOf).
    # A category's colors sit on its data source, the field declared there too: Tableau
    # ignores them on a worksheet and draws its default colors (found opening it in Tableau).
    pane_color = sheet[by_type["bar_stacked"].id].find(".//pane/encodings/color").get("column")
    ds_name, local = pane_color[1:].split("].", 1)
    source = root.find(f"datasources/datasource[@name='{ds_name}']")
    stacked = source.find(f"style/style-rule[@element='mark']/encoding[@field='{local}']")
    assert stacked.get("type") == "palette"
    assert source.find(f"column-instance[@name='{local}']") is not None
    assert (
        sheet[by_type["bar_stacked"].id].find(".//table/style/style-rule/encoding[@type='palette']")
        is None
    )
    # Each value is pinned to its color in the preview's order (values sorted), as Tableau's
    # own workbooks write it; found end to end, where Tableau's sort order swapped two colors.
    color_field = by_type["bar_stacked"].color.field
    values = sorted(
        str(t["value"])
        for t in next(c for c in profile["columns"] if c["name"] == color_field)["top_values"]
    )
    pinned = [(m.get("to"), m.findtext("bucket")) for m in stacked.findall("map")]
    assert pinned == [
        (PALETTES["ocean"][i % len(PALETTES["ocean"])], f'"{v}"') for i, v in enumerate(values)
    ]
    heat = sheet[by_type["heatmap"].id].find(".//style-rule[@element='mark']/encoding")
    assert tuple(c.text for c in heat.find("color-palette")) == RAMPS["ocean"]
    single = sheet[by_type["bar"].id].find(".//pane/style/style-rule/format[@attr='mark-color']")
    assert single.get("value") == PALETTES["ocean"][0]

    # Background, text and titles as the preview draws them.
    back, text = BACKGROUNDS["dark"]
    for ws in sheet.values():
        assert ws.find(".//style-rule[@element='table']/format").get("value") == back
        assert ws.find(".//style-rule[@element='worksheet']/format").get("value") == text
        run = ws.find("layout-options/title/formatted-text/run")
        card = (
            ws.find("table/panes/pane/mark").get("class") == "Text"
            and ws.find("table/panes/pane/encodings/text") is not None
            and ws.find("table/rows").text is None
        )  # a number card: its name in grey
        want = twb.MUTED["dark"] if card else text
        assert (run.get("fontsize"), run.get("fontcolor")) == (str(TITLE_SIZES["large"]), want)
    for dash in root.iter("dashboard"):
        # The page a shade darker than the cards on it.
        assert dash.find("style/style-rule/format").get("value") == twb.CARD_COLORS["dark"][0]

    # Layout: each chart spans the same share of the width, from the same column; charts on
    # one grid row line up, and a chart higher on the grid sits higher in Tableau.
    zones = _zones(xml)
    scale = twb.ZONE_SCALE
    for chart in spec.charts:
        z, p = zones[names[chart.id]], chart.position
        assert abs(z["x"] - p.col * scale / 12) <= 2, chart.id
        assert abs(z["w"] - p.w * scale / 12) <= 2, chart.id
    for a in spec.charts:
        for b in spec.charts:
            za, zb = zones[names[a.id]], zones[names[b.id]]
            if za["page"] != zb["page"]:
                continue
            if a.position.row == b.position.row:
                assert za["y"] == zb["y"], (a.id, b.id)
            elif a.position.row < b.position.row:
                assert za["y"] < zb["y"], (a.id, b.id)


def test_a_new_theme_keeps_each_fixed_color_in_its_place(profile):
    spec = designed(profile, {"op": "set_color", "chart_id": "c4", "field": None,
                              "value": PALETTES["tableau10"][2]})  # fmt: skip
    themed = designed(profile, {"op": "set_color", "chart_id": "c4", "field": None,
                                "value": PALETTES["tableau10"][2]},
                      {"op": "set_theme", "theme": {"palette": "sunset"}})  # fmt: skip
    assert spec.chart("c4").color.value == PALETTES["tableau10"][2]
    assert themed.chart("c4").color.value == PALETTES["sunset"][2]
    # A color outside the theme is refused; brand colors make a theme.
    parsed, _ = ops.parse_ops([{"op": "set_color", "chart_id": "c4", "field": None,
                                "value": "#123456"}])  # fmt: skip
    assert ops.apply(themed, parsed, profile)[0] is None
    parsed, problems = ops.parse_ops(
        [{"op": "set_theme", "theme": {"palette": "custom", "colors": ["#123456", "#abcdef"]}}]
    )
    branded, problems = ops.apply(themed, parsed, profile)
    assert problems == [] and branded.chart("c4").color.value == "#123456"
    assert ops.parse_ops([{"op": "set_theme", "theme": {"palette": "custom", "colors": []}}])[1]


def test_a_saved_layout_fills_another_dashboard_in_order(profile):
    spec = designed(profile, {"op": "set_layout", "layout": "kpi_side"})
    boxes = layouts.boxes_of(spec.charts)
    other = rules.build(profile, "ds-2", "orders.csv")
    parsed, _ = ops.parse_ops([{"op": "set_layout", "boxes": [b.model_dump() for b in boxes]}])
    placed, problems = ops.apply(other, parsed, profile)
    assert problems == []
    kpis = [c.position for c in placed.charts if c.type == "kpi"]
    assert all(p.col == 0 and p.w == 3 for p in kpis)


async def upload(client, headers, design=None):
    files = {"file": ("orders.csv", SAMPLE_CSV.read_bytes(), "text/csv")}
    data = {"design": json.dumps(design)} if design else {}
    response = await client.post("/datasets", files=files, data=data, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["dashboard"]


async def test_designs_are_saved_for_the_organization_and_used_on_upload(client, as_, platform):
    platform.models = []
    made = await upload(client, as_("ana"), {"layout": "kpi_side",
                                             "theme": {"palette": "greyscale"}})  # fmt: skip
    assert made["spec"]["theme"]["palette"] == "greyscale"
    kpis = [c["position"] for c in made["spec"]["charts"] if c["type"] == "kpi"]
    assert all(p["col"] == 0 and p["w"] == 3 for p in kpis)

    saved = await client.post("/templates", json={"name": " Board  pack ",
                                                  "dashboard_id": made["id"]},
                              headers=as_("ana"))  # fmt: skip
    assert saved.status_code == 201, saved.text
    template = saved.json()["template"]
    assert template["name"] == "Board pack" and template["theme"]["palette"] == "greyscale"
    assert {b["kind"] for b in template["boxes"]} == {"kpi", "chart"}

    # Everyone in the organization sees it and can use it; another organization doesn't.
    async def saved_by_org(headers):  # the organization's own, after the ready-made ones
        listed = (await client.get("/templates", headers=headers)).json()["templates"]
        return [t for t in listed if not t.get("built_in")]

    listed = await saved_by_org(as_("bea"))
    assert [(t["name"], t["mine"], t["can_delete"]) for t in listed] == [
        ("Board pack", False, False)
    ]  # fmt: skip
    assert await saved_by_org(as_("cat", org=ORG_B)) == []
    used = await upload(client, as_("bea"), {"boxes": template["boxes"],
                                             "theme": template["theme"]})  # fmt: skip
    assert used["spec"]["theme"]["palette"] == "greyscale"

    # Only who saved it (or an admin) deletes it; another organization can't see it at all.
    path = f"/templates/{template['id']}"
    assert (await client.delete(path, headers=as_("bea"))).status_code == 403
    assert (await client.delete(path, headers=as_("cat", org=ORG_B))).status_code == 404
    assert (await client.delete(path, headers=as_("ana"))).status_code == 204
    assert await saved_by_org(as_("ana")) == []

    # A design that can't be read is refused before the file is read.
    files = {"file": ("orders.csv", SAMPLE_CSV.read_bytes(), "text/csv")}
    bad = await client.post("/datasets", files=files, data={"design": "{"}, headers=as_("ana"))
    assert bad.status_code == 422
