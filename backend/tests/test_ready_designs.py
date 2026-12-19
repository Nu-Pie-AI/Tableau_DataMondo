"""Ready-made designs (docs/spec.md 5.6): listed with the saved ones, used like them, and
drawn the same in the workbook: the page, card colors, corners and outline."""

from __future__ import annotations

from lxml import etree

from app.tableau_builder import designs, layouts, rules
from app.tableau_builder.spec import MAX_CHARTS, Chart, Spec, Theme, page_and_card
from app.tableau_builder.tableau import twb, validate
from tests.helpers import sample_parquet
from tests.test_design import upload


def test_each_design_is_a_valid_layout_and_theme():
    views = designs.views()
    assert [v["id"] for v in views] == ["builtin:soft-cards", "builtin:people-metrics",
                                        "builtin:finance-grid"]  # fmt: skip
    for v in views:
        assert not v["can_delete"] and v["built_in"] and v["description"]
        theme = Theme.model_validate(v["theme"])
        assert theme.palette == "custom" and len(theme.colors) == 6
        boxes = [layouts.Box.model_validate(b) for b in v["boxes"]]
        assert len(boxes) <= MAX_CHARTS  # a dashboard's most charts: more can't be applied
        # No two boxes overlap, and none runs past the grid's 12 columns.
        cells = [(b.col + i, b.row + j) for b in boxes for i in range(b.w) for j in range(b.h)]
        assert len(cells) == len(set(cells))
        assert all(b.col + b.w <= 12 for b in boxes)


def test_the_workbook_draws_a_designs_page_and_cards(tmp_path):
    parquet, profile = sample_parquet(tmp_path)
    finance = next(d for d in designs.DESIGNS if d["id"] == "finance-grid")
    spec = rules.build(profile, "ds-1", "orders.csv")
    spec = spec.model_copy(update={"theme": finance["theme"]})
    xml, _, _ = twb.build_twb(spec, profile, caption="orders", hyper_path="x.hyper")
    assert validate.problems(xml) == []
    root = etree.fromstring(xml)
    page, card = page_and_card(spec.theme)
    assert (page, card) == ("#f7f8fa", "#ffffff")
    for dash in root.iterfind("dashboards/dashboard"):
        assert dash.find("style/style-rule[@element='table']/format").get("value") == page
    looks = [
        {f.get("attr"): f.get("value") for f in z.find("zone-style")}
        for z in root.iterfind("dashboards/dashboard/zones//zone")
        if z.find("zone-style") is not None and z.get("type-v2") != "title"
    ]
    assert looks and all(
        lk["border-style"] == "solid" and lk["border-color"] == "#b4b4b4"
        and lk["border-width"] == "1" and lk["corner-radius"] == "0"
        and lk["background-color"] == card
        for lk in looks
    )  # fmt: skip
    # The standard look when the theme says nothing: borderless rounded cards.
    plain = Spec.model_validate({**spec.model_dump(), "theme": {"palette": "tableau10"}})
    xml, _, _ = twb.build_twb(plain, profile, caption="orders", hyper_path="x.hyper")
    zone = next(
        z for z in etree.fromstring(xml).iterfind("dashboards/dashboard/zones//zone")
        if z.find("zone-style") is not None and z.get("type-v2") != "title"
    )  # fmt: skip
    look = {f.get("attr"): f.get("value") for f in zone.find("zone-style")}
    assert (look["border-style"], look["corner-radius"]) == ("none", "12")


async def test_ready_made_designs_are_listed_and_used_on_upload(client, as_, platform):
    platform.models = []
    listed = (await client.get("/templates", headers=as_("ana"))).json()["templates"]
    ready = [t for t in listed if t.get("built_in")]
    assert [t["name"] for t in ready] == ["Soft cards", "People metrics", "Finance grid"]
    people = ready[1]
    made = await upload(client, as_("ana"), {"boxes": people["boxes"], "theme": people["theme"]})
    theme = made["spec"]["theme"]
    assert (theme["page"], theme["card"], theme["radius"]) == ("#eef1f4", "#fdfdfd", 10)
    assert theme["colors"][0] == "#108896"
    # The six number cards across the top, as the design places them.
    kpis = sorted(c["position"]["col"] for c in made["spec"]["charts"] if c["type"] == "kpi")
    assert all(c in (0, 2, 4, 6, 8, 10) for c in kpis)


def _kpi(i: int) -> Chart:
    return Chart.model_validate({"id": f"k{i}", "type": "kpi", "title": f"K{i}",
                                 "y": {"field": "Sales", "agg": "sum"}})  # fmt: skip


def test_number_cards_share_a_row_the_data_does_not_fill():
    # Three numbers in a design for six: they spread across the row, no blank places left.
    people = next(d for d in designs.DESIGNS if d["id"] == "people-metrics")
    placed = layouts.fill([_kpi(i) for i in range(3)], people["boxes"])
    assert [(placed[f"k{i}"].col, placed[f"k{i}"].w) for i in range(3)] == [(0, 4), (4, 4), (8, 4)]
    # A full row stays exactly as designed.
    placed = layouts.fill([_kpi(i) for i in range(6)], people["boxes"])
    assert [placed[f"k{i}"].w for i in range(6)] == [2] * 6
    # A row with a gap between its places isn't stretched.
    gapped = [layouts.Box(kind="kpi", col=0, row=0, w=3, h=2),
              layouts.Box(kind="kpi", col=6, row=0, w=3, h=2)]  # fmt: skip
    placed = layouts.fill([_kpi(0)], gapped)
    assert (placed["k0"].col, placed["k0"].w) == (0, 3)


def test_a_number_is_sized_to_fit_its_card():
    spec = Spec.model_validate({"title": "t", "dataset_id": "ds-1", "charts": [
        {**_kpi(0).model_dump(), "position": {"col": 0, "row": 0, "w": 1, "h": 2}},
        {**_kpi(1).model_dump(), "position": {"col": 0, "row": 2, "w": 6, "h": 2}},
    ]})  # fmt: skip
    narrow, wide = spec.charts
    assert twb.number_text(604_312.5, None) == "604.3K"
    assert twb.number_text(0.25, {"format": "percent"}) == "25.0%"
    assert twb.number_text(4612, None) == "4,612"
    small = twb.number_size(spec, narrow, "604.3K")
    assert twb.NUMBER_MIN_PX <= small < twb.NUMBER_PX
    assert twb.number_size(spec, wide, "604.3K") == twb.NUMBER_PX
