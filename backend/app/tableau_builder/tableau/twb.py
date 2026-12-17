"""Dashboard spec -> Tableau workbook XML (``.twb``), docs/spec.md section 8.

Built with lxml from the spec, one function per chart type. Each data file of the dashboard is
one data source: the ``.hyper`` extract packed next to it (``Data/Extracts/<name>.hyper``, table
``Extract.Extract``), with one column per profile column. A sheet uses its chart's source; a
dashboard filter goes on the sheets of its source, as Tableau's "All using this data source".

Field references follow Tableau's own naming:
``[<derivation>:<field>:<key>]``, e.g. ``[sum:Sales:qk]``, ``[none:Region:nk]``,
``[tmn:Order Date:qk]`` (continuous month), ``[tmn:Order Date:ok]`` (discrete month).

The same meanings as the preview's DuckDB queries: SUM, AVG, COUNT (non-null), COUNTD, MIN,
MAX; dates truncated; nulls kept; filters as worksheet filters (not extract filters), so people
can change them in Tableau.

Checked in Tableau Desktop 2026.3 (14 Dec 2026): a workbook with every chart type opens, and
each sheet's mark count and total match DuckDB. The header, layout, map country and background
map follow the Superstore sample that ships with Tableau (see WORKBOOK_VERSION).
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from typing import Any

from lxml import etree

from app.tableau_builder import fields, query
from app.tableau_builder.spec import (
    BACKGROUNDS,
    FIRST_SOURCE,
    RAMPS,
    TITLE_SIZES,
    Chart,
    Filter,
    Spec,
    palette_of,
    ramp_of,
)

USER_NS = "http://www.tableausoftware.com/xml/user"
# Written the way Tableau writes its own workbooks (checked against the Superstore sample that
# ships with Tableau 2026.3): format version 18.1, no original-version, and the format features
# used listed one by one. Version 26.1 with <ManifestByVersion/> turns on every newer feature,
# each with required attributes we don't write, and Tableau 2026.3 refuses to open it
# (error D2E8DA72). Checked by opening the result in Tableau Desktop 2026.3, 14 Dec 2026.
WORKBOOK_VERSION = "18.1"
FORMAT_FEATURES = (
    "SheetIdentifierTracking",  # <simple-id> on sheets
    "SortTagCleanup",  # <computed-sort>
    "WindowsPersistSimpleIdentifiers",
)
SOURCE_BUILD = "0.0.0 (0000.0.0.0)"
# A grid row in the workbook is the spec's row height plus the preview's gap between cards, so
# each chart gets the height it has on screen. A dashboard taller than one screen is cut into
# pages, one Tableau dashboard tab each ("Title", "Title (2)", ...), between rows of charts: a
# page is at most PAGE_PX high, or one band of charts that can't be cut. Each page fills the
# window ("Automatic"). Squeezing every chart into one window crushed them: bars with no room
# to draw, overlapping labels.
GRID_GAP_PX = 12  # frontend/src/styles.css .grid gap
PAGE_PX = 760
REFERENCE_WIDTH = 1200  # the width pies and fixed columns are sized for
# Chart titles as the preview shows them (14 px semibold), not Tableau's large light default.
TITLE_RUN = {"bold": "true", "fontsize": "11"}
ZONE_SCALE = 100_000  # zone x, y, w, h are in 1/100000 of the dashboard
HYPER_TABLE = "[Extract].[Extract]"

DATATYPE = {
    "text": "string",
    "integer": "integer",
    "number": "real",
    "date": "date",
    "datetime": "datetime",
    "boolean": "boolean",
}
# ADO type codes Tableau writes in metadata records.
REMOTE_TYPE = {"text": 129, "integer": 20, "number": 5, "date": 133, "datetime": 135,
               "boolean": 11}  # fmt: skip
AGG_PREFIX = {"sum": "sum", "avg": "avg", "count": "cnt", "countd": "ctd", "min": "min",
              "max": "max"}  # fmt: skip
AGG_DERIVATION = {"sum": "Sum", "avg": "Avg", "count": "Count", "countd": "CountD",
                  "min": "Min", "max": "Max"}  # fmt: skip
# Number formats a field can have (docs/spec.md section 5.5), as Tableau writes them.
FORMATS = {"integer": "n#,##0;-#,##0", "decimal": "n#,##0.00;-#,##0.00", "percent": "p0.0%"}
DATE_PREFIX = {"year": "tyr", "quarter": "tqr", "month": "tmn", "week": "twk", "day": "tdy"}
DATE_DERIVATION = {"year": "Year-Trunc", "quarter": "Quarter-Trunc", "month": "Month-Trunc",
                   "week": "Week-Trunc", "day": "Day-Trunc"}  # fmt: skip
MARK = {
    "bar": "Bar", "bar_horizontal": "Bar", "bar_stacked": "Bar", "line": "Line",
    "area": "Area", "scatter": "Circle", "pie": "Pie", "kpi": "Text", "table": "Text",
    "heatmap": "Square", "map": "Automatic",  # a geocoded field + Automatic = filled map
}  # fmt: skip
GEO_ROLE = {"country": "[Country].[Name]", "state": "[State].[Name]"}
# How a sheet fits its dashboard zone. "entire-view" squeezes a table's rows into the zone until
# the labels overlap; a table keeps its row height and scrolls instead.
ZOOM = {"table": "fit-width"}
# Tableau draws a pie at a fixed size, not fitted to its zone: size 1 is a small circle. Pie
# diameters measured in Tableau Desktop 2026.3 (dashboard image exports) for the mark's "size":
# not linear, so the size for a diameter is read off these points. Each pie gets the size that
# fills 85% of the room under its zone's title when the dashboard is REFERENCE_WIDTH wide; a
# wider window leaves room to spare.
PIE_DIAMETERS = ((0.79, 65), (1.7, 230), (2.0, 270), (2.4, 325))  # (size, px)
PIE_FILL = 0.85
# The heatmap's color ramp, low to high: Tableau's Blue-Teal ends. Written into the sheet so
# Tableau doesn't pick its own default; the preview uses the same two colors
# (frontend/src/preview/vegalite.ts HEAT_RAMP).
HEAT_RAMP = RAMPS["tableau10"]  # the default theme's; a sheet uses its theme's (ramp_of)
# Color legends sit at the right of their chart, as in the preview; this wide, in pixels.
LEGEND_PX = 140
# Charts that show a color legend in the preview: a color field, a pie's slices, a heatmap.
# A map (a stand-in bar in the preview) and a table show none.
NO_LEGEND = ("map", "table", "kpi")
PIE_TITLE_PX = 50  # the zone's title and padding above the pie
PIE_SIZES = (0.5, 4.0)


def bracket(name: str) -> str:
    """A Tableau field name: ``[name]`` with ``]`` doubled."""
    return "[" + name.replace("]", "]]") + "]"


def datasource_name(dataset_id: str, key: str = FIRST_SOURCE) -> str:
    seed = dataset_id if key == FIRST_SOURCE else f"{dataset_id}/{key}"
    return "federated." + hashlib.sha1(seed.encode()).hexdigest()[:28]


@dataclass(frozen=True)
class Source:
    """One data file of the dashboard, as the workbook names it."""

    key: str
    profile: dict[str, Any]
    caption: str
    hyper_path: str

    @property
    def cols(self) -> dict[str, dict[str, Any]]:
        return {c["name"]: c for c in self.profile["columns"]}


def stable_uuid(*parts: str) -> str:
    return "{" + str(uuid.uuid5(uuid.NAMESPACE_URL, "/".join(parts))).upper() + "}"


@dataclass(frozen=True)
class Instance:
    """One column instance: a field with a derivation, as Tableau names it."""

    field: str
    derivation: str  # None, Sum, Month-Trunc, ...
    prefix: str  # none, sum, tmn, ...
    kind: str  # nominal, ordinal, quantitative

    @property
    def key(self) -> str:
        return {"nominal": "nk", "ordinal": "ok", "quantitative": "qk"}[self.kind]

    @property
    def name(self) -> str:
        return "[" + f"{self.prefix}:{self.field}:{self.key}".replace("]", "]]") + "]"


class Sheet:
    """Collects what one worksheet refers to, so its dependencies list exactly that."""

    def __init__(self, ds: str, cols: dict[str, dict[str, Any]]) -> None:
        self.ds = ds
        self.cols = cols
        self.instances: dict[str, Instance] = {}

    def ref(self, inst: Instance) -> str:
        self.instances[inst.name] = inst
        return f"[{self.ds}].{inst.name}"

    def dim(self, field: str, date_part: str | None = None, *, continuous: bool = False) -> str:
        col = self.cols[field]
        if date_part and col["type"] in ("date", "datetime"):
            kind = "quantitative" if continuous else "ordinal"
            return self.ref(
                Instance(field, DATE_DERIVATION[date_part], DATE_PREFIX[date_part], kind)
            )
        if col["type"] in ("integer", "number") and continuous:
            return self.ref(Instance(field, "None", "none", "quantitative"))
        return self.ref(Instance(field, "None", "none", "nominal"))

    def measure(self, field: str, agg: str) -> str:
        if agg == "none":
            return self.ref(Instance(field, "None", "none", "quantitative"))
        return self.ref(Instance(field, AGG_DERIVATION[agg], AGG_PREFIX[agg], "quantitative"))


def _sub(parent: etree._Element, tag: str, attrs: dict[str, Any] | None = None, text=None):
    el = etree.SubElement(parent, tag, {k: str(v) for k, v in (attrs or {}).items()})
    if text is not None:
        el.text = text
    return el


def _column_xml(parent: etree._Element, col: dict[str, Any]) -> None:
    role = "measure" if col["role"] == "measure" else "dimension"
    if col["type"] in ("integer", "number") and role == "measure":
        kind = "quantitative"
    elif col["type"] in ("date", "datetime") or col["type"] in ("integer", "number"):
        kind = "ordinal"
    else:
        kind = "nominal"
    attrs = {"datatype": DATATYPE[col["type"]], "name": bracket(col["name"]), "role": role,
             "type": kind}  # fmt: skip
    if col.get("label"):
        attrs["caption"] = col["label"]
    elif col.get("formula"):
        attrs["caption"] = col["name"]
    if col.get("default_agg") in AGG_DERIVATION:
        attrs["aggregation"] = AGG_DERIVATION[col["default_agg"]]
    if col.get("format") in FORMATS:
        attrs["default-format"] = FORMATS[col["format"]]
    if col.get("hidden"):
        attrs["hidden"] = "true"
    if col.get("geo") in GEO_ROLE:
        attrs["semantic-role"] = GEO_ROLE[col["geo"]]
    column = _sub(parent, "column", attrs)
    if col.get("formula"):
        _sub(column, "calculation", {"class": "tableau", "formula": col["formula"]})


# ---- Data source -----------------------------------------------------------------------------


def _datasource(sources: etree._Element, spec: Spec, src: Source) -> str:
    profile, caption, hyper_path = src.profile, src.caption, src.hyper_path
    ds = datasource_name(spec.dataset_id, src.key)
    seed = spec.dataset_id if src.key == FIRST_SOURCE else f"{spec.dataset_id}/{src.key}"
    leaf = "hyper." + hashlib.sha1((seed + "leaf").encode()).hexdigest()[:28]
    source = _sub(sources, "datasource", {"caption": caption, "inline": "true", "name": ds,
                                          "version": WORKBOOK_VERSION})  # fmt: skip
    federated = _sub(source, "connection", {"class": "federated"})
    named = _sub(federated, "named-connections")
    one = _sub(named, "named-connection", {"caption": caption, "name": leaf})
    _sub(one, "connection", {
        "authentication": "auth-none", "author-locale": "en_US", "class": "hyper",
        "dbname": hyper_path, "default-settings": "yes", "schema": "Extract", "sslmode": "",
        "tablename": "Extract", "username": "tableau_internal_user",
    })  # fmt: skip
    _sub(federated, "relation", {"connection": leaf, "name": "Extract", "table": HYPER_TABLE,
                                 "type": "table"})  # fmt: skip
    records = _sub(federated, "metadata-records")
    stored = [c for c in profile["columns"] if not c.get("formula")]
    for ordinal, col in enumerate(stored):
        record = _sub(records, "metadata-record", {"class": "column"})
        _sub(record, "remote-name", text=col["name"])
        _sub(record, "remote-type", text=str(REMOTE_TYPE[col["type"]]))
        _sub(record, "local-name", text=bracket(col["name"]))
        _sub(record, "parent-name", text="[Extract]")
        _sub(record, "remote-alias", text=col["name"])
        _sub(record, "ordinal", text=str(ordinal))
        _sub(record, "local-type", text=DATATYPE[col["type"]])
        agg = "Sum" if col["type"] in ("integer", "number") else "Count"
        if col["type"] in ("date", "datetime"):
            agg = "Year"
        _sub(record, "aggregation", text=agg)
        _sub(record, "contains-null", text="true")
    _sub(source, "aliases", {"enabled": "yes"})
    for col in profile["columns"]:
        _column_xml(source, col)
    _sub(source, "layout", {"dim-percentage": "0.5", "measure-percentage": "0.4",
                            "dim-ordering": "alphabetic", "measure-ordering": "alphabetic",
                            "show-structure": "true"})  # fmt: skip
    if any(col.get("geo") == "state" for col in profile["columns"]):
        # States are US states (docs/spec.md section 5.1). Without a country Tableau can't place
        # them and the map draws no marks; Tableau's own Superstore sets it the same way.
        values = _sub(source, "semantic-values")
        _sub(values, "semantic-value", {"key": "[Country].[Name]", "value": '"United States"'})
    return ds


# ---- Filters ---------------------------------------------------------------------------------


def _literal(value: Any, col: dict[str, Any]) -> str:
    """A member value as Tableau writes it: strings quoted, dates as #YYYY-MM-DD#."""
    if col["type"] in ("integer", "number"):
        number = float(value)
        return (
            str(int(number)) if number.is_integer() and col["type"] == "integer" else repr(number)
        )
    if col["type"] == "boolean":
        return "true" if str(value).lower() == "true" else "false"
    if col["type"] in ("date", "datetime"):
        return f"#{str(value)[:10]}#"
    return '"' + str(value).replace('"', '""') + '"'


def _filter(view: etree._Element, sheet: Sheet, f: Filter) -> str:
    """Adds one filter to the view; answers the filtered column's reference (for slices)."""
    col = sheet.cols[f.field]
    if f.op in ("in", "not_in"):
        column = sheet.ref(Instance(f.field, "None", "none", "nominal"))
        level = column.split("].", 1)[1]
        el = _sub(view, "filter", {"class": "categorical", "column": column})
        members = [
            {"function": "member", "level": level, "member": _literal(v, col)}
            for v in (f.values or [])
        ]
        if f.op == "in":
            group = _sub(el, "groupfilter", {
                "function": "union", f"{{{USER_NS}}}ui-domain": "database",
                f"{{{USER_NS}}}ui-enumeration": "inclusive",
                f"{{{USER_NS}}}ui-marker": "enumerate",
            })  # fmt: skip
            for m in members:
                _sub(group, "groupfilter", m)
        else:
            group = _sub(el, "groupfilter", {
                "function": "except", f"{{{USER_NS}}}ui-domain": "database",
                f"{{{USER_NS}}}ui-enumeration": "exclusive",
                f"{{{USER_NS}}}ui-marker": "enumerate",
            })  # fmt: skip
            _sub(group, "groupfilter", {"function": "level-members", "level": level})
            union = _sub(group, "groupfilter", {"function": "union"})
            for m in members:
                _sub(union, "groupfilter", m)
        return column
    # between / last_n: a range on the row values (Tableau's "Range of values" / dates)
    if f.op == "last_n":
        span = query.last_n_range(f, col)
        low, high = (span[0].isoformat(), span[1].isoformat()) if span else (None, None)
    else:
        low, high = f.min, f.max
    dates = col["type"] in ("date", "datetime")
    column = sheet.ref(Instance(f.field, "None", "none", "quantitative"))
    el = _sub(view, "filter", {"class": "quantitative", "column": column,
                               "included-values": "in-range"})  # fmt: skip
    if low is not None:
        _sub(el, "min", text=f"#{str(low)[:10]}#" if dates else repr(float(low)))
    if high is not None:
        _sub(el, "max", text=f"#{str(high)[:10]}#" if dates else repr(float(high)))
    return column


# ---- Worksheets ------------------------------------------------------------------------------


def _shelves(chart: Chart, sheet: Sheet) -> tuple[str, str, dict[str, list[str]], str | None]:
    """(rows, cols, encodings, sort-by column) for one chart."""
    t = chart.type
    y = sheet.measure(chart.y.field, chart.y.agg)
    enc: dict[str, list[str]] = {}
    color = chart.color.field
    if color and t not in ("kpi", "map", "pie", "heatmap", "table"):
        enc["color"] = [sheet.dim(color)]
    x_field = chart.x.field if chart.x else None
    part = chart.x.date_part if chart.x else None

    if t == "kpi":
        enc["text"] = [y]
        return "", "", enc, None
    assert x_field is not None
    if t in ("bar", "bar_stacked"):
        return y, sheet.dim(x_field, part), enc, None
    if t == "bar_horizontal":
        return sheet.dim(x_field, part), y, enc, None
    if t in ("line", "area"):
        return y, sheet.dim(x_field, part, continuous=True), enc, None
    if t == "scatter":
        return y, sheet.measure(x_field, "none"), enc, None
    if t == "pie":
        enc["color"] = [sheet.dim(x_field, part)]
        enc["wedge-size"] = [y]
        enc["text"] = [y]  # Tableau's Label shelf
        return "", "", enc, None
    if t == "table":
        rows = sheet.dim(x_field, part)
        if color:
            rows = f"({rows} / {sheet.dim(color)})"
        enc["text"] = [y]
        return rows, "", enc, None
    if t == "heatmap":
        assert color is not None
        enc["color"] = [y]
        return sheet.dim(color), sheet.dim(x_field, part), enc, None
    if t == "map":
        enc["lod"] = [sheet.dim(x_field)]
        enc["color"] = [y]
        lat = f"[{sheet.ds}].[Latitude (generated)]"
        lon = f"[{sheet.ds}].[Longitude (generated)]"
        return lat, lon, enc, None
    raise ValueError(t)  # pragma: no cover


def _size_for_diameter(px: float) -> float:
    """Linear between the measured points (and past the ends, along the nearest pair)."""
    points = PIE_DIAMETERS
    for (s0, d0), (s1, d1) in zip(points, points[1:], strict=False):
        if px <= d1 or (s1, d1) == points[-1]:
            return s0 + (px - d0) * (s1 - s0) / (d1 - d0)
    raise AssertionError  # pragma: no cover


def pie_size(spec: Spec, chart: Chart) -> str:
    """The mark size that makes a pie fill its dashboard zone (see PIE_DIAMETERS)."""
    p = chart.position
    assert p is not None
    width = p.w * REFERENCE_WIDTH / spec.grid.columns - LEGEND_PX  # a pie has a legend
    height = p.h * row_px(spec) - PIE_TITLE_PX
    size = _size_for_diameter(PIE_FILL * min(width, height))
    low, high = PIE_SIZES
    return f"{min(max(size, low), high):.2f}"


def title_run(spec: Spec) -> dict[str, str]:
    """A chart title as the preview draws it: bold, the theme's size (and color on dark)."""
    run = {**TITLE_RUN, "fontsize": str(TITLE_SIZES[spec.theme.font_size])}
    if spec.theme.background != "light":
        run["fontcolor"] = BACKGROUNDS[spec.theme.background][1]
    return run


def _worksheet(parent: etree._Element, spec: Spec, chart: Chart, name: str, ds: str,
               caption: str, cols: dict[str, dict[str, Any]],
               spark: bool = False) -> str | None:  # fmt: skip
    """Writes the sheet; answers the column its color legend shows, if the preview has one.

    ``spark``: a number card's trend line (docs/spec.md 5.7), with its axes hidden."""
    sheet = Sheet(ds, cols)
    ws = _sub(parent, "worksheet", {"name": name})
    layout = _sub(ws, "layout-options")
    title = _sub(_sub(layout, "title"), "formatted-text")
    _sub(title, "run", title_run(spec), text=chart.title)
    table = _sub(ws, "table")
    view = _sub(table, "view")
    _sub(_sub(view, "datasources"), "datasource", {"caption": caption, "name": ds})
    if chart.type == "map":
        # Tableau's background map, as its own map sheets ask for it; without it the marks sit on
        # empty latitude and longitude axes.
        _sub(_sub(view, "mapsources"), "mapsource", {"name": "Tableau"})
    deps = _sub(view, "datasource-dependencies", {"datasource": ds})

    rows, columns, enc, _ = _shelves(chart, sheet)
    applies = [f for f in spec.filters if f.source == chart.source] + chart.filters
    slices = [_filter(view, sheet, f) for f in applies]
    # Sort: by the measure (computed) or by the category itself (alphabetic).
    if chart.sort is not None and chart.x is not None and chart.type not in ("kpi", "scatter"):
        x_ref = next(
            (r for r in (rows, columns, *enc.get("color", [])) if chart.x.field in r), None
        )
        if x_ref and ":qk]" not in x_ref:
            direction = chart.sort.dir.upper()
            if chart.sort.by == "y":
                _sub(view, "computed-sort", {
                    "column": x_ref, "direction": direction,
                    "using": sheet.measure(chart.y.field, chart.y.agg),
                })  # fmt: skip
            else:
                _sub(view, "alphabetic-sort", {"column": x_ref, "direction": direction})
    if slices:
        s = _sub(view, "slices")
        for column in dict.fromkeys(slices):
            _sub(s, "column", text=column)
    _sub(view, "aggregation", {"value": "false" if chart.type == "scatter" else "true"})

    # Dependencies: the base columns, then their instances.
    used = sorted({i.field for i in sheet.instances.values()})
    for field in used:
        _column_xml(deps, cols[field])
    if chart.type == "map":
        for generated in ("Latitude (generated)", "Longitude (generated)"):
            _sub(deps, "column", {"caption": generated, "datatype": "real",
                                  "name": bracket(generated), "role": "measure",
                                  "type": "quantitative", "value": "0.0"})  # fmt: skip
    for inst in sorted(sheet.instances.values(), key=lambda i: i.name):
        _sub(deps, "column-instance", {"column": bracket(inst.field),
                                       "derivation": inst.derivation, "name": inst.name,
                                       "pivot": "key", "type": inst.kind})  # fmt: skip
    # The view's children must follow the schema's order: dependencies right after the
    # datasources (and the map source, on a map).
    view.remove(deps)
    view.insert(2 if view.find("mapsources") is not None else 1, deps)

    style = _sub(table, "style")
    if spark:
        rule = _sub(style, "style-rule", {"element": "axis"})
        for scope, ref in (("rows", rows), ("cols", columns)):
            _sub(rule, "format", {"attr": "display", "class": "0", "field": ref,
                                  "scope": scope, "value": "false"})  # fmt: skip
    if spec.theme.background != "light":
        # The theme's background and text, as the preview draws them.
        back, text = BACKGROUNDS[spec.theme.background]
        rule = _sub(style, "style-rule", {"element": "table"})
        _sub(rule, "format", {"attr": "background-color", "value": back})
        rule = _sub(style, "style-rule", {"element": "worksheet"})
        _sub(rule, "format", {"attr": "color", "value": text})
    if chart.type == "kpi":
        rule = _sub(style, "style-rule", {"element": "cell"})
        _sub(rule, "format", {"attr": "text-align", "value": "center"})
    if chart.type in ("heatmap", "map"):
        # A measure on color: the theme's ramp, low to high.
        rule = _sub(style, "style-rule", {"element": "mark"})
        ramp = _sub(rule, "encoding", {"attr": "color", "field": enc["color"][0],
                                       "type": "custom-interpolated"})  # fmt: skip
        palette = _sub(ramp, "color-palette", {"custom": "true", "name": "",
                                               "type": "ordered-sequential"})  # fmt: skip
        for color in ramp_of(spec.theme):
            _sub(palette, "color", text=color)
    elif enc.get("color"):
        # A category on color: the theme's palette, in the preview's order (values sorted).
        rule = _sub(style, "style-rule", {"element": "mark"})
        coded = _sub(rule, "encoding", {"attr": "color", "field": enc["color"][0],
                                        "type": "palette"})  # fmt: skip
        palette = _sub(coded, "color-palette", {"custom": "true", "name": "",
                                                "type": "regular"})  # fmt: skip
        for color in palette_of(spec.theme):
            _sub(palette, "color", text=color)
    panes = _sub(table, "panes")
    pane = _sub(panes, "pane", {"selection-relaxation-option": "selection-relaxation-allow"})
    _sub(_sub(pane, "view"), "breakdown", {"value": "auto"})
    _sub(pane, "mark", {"class": MARK[chart.type]})
    if "color" not in enc and chart.type not in ("kpi", "table"):
        # One color: the chart's own, or the theme's first (the preview's default).
        rule = _sub(_sub(pane, "style"), "style-rule", {"element": "mark"})
        value = chart.color.value or palette_of(spec.theme)[0]
        _sub(rule, "format", {"attr": "mark-color", "value": value})
    if enc:
        encodings = _sub(pane, "encodings")
        for channel in ("color", "size", "wedge-size", "text", "lod"):
            for column in enc.get(channel, []):
                _sub(encodings, channel, {"column": column})
    if chart.type == "kpi":
        rule = _sub(_sub(pane, "style"), "style-rule", {"element": "mark"})
        _sub(rule, "format", {"attr": "font-size", "value": "28"})
    if chart.type == "pie":
        rule = _sub(_sub(pane, "style"), "style-rule", {"element": "mark"})
        _sub(rule, "format", {"attr": "size", "value": pie_size(spec, chart)})
    _sub(table, "rows", text=rows or None)
    _sub(table, "cols", text=columns or None)
    _sub(ws, "simple-id", {"uuid": stable_uuid(spec.dataset_id, "sheet", name)})
    return enc["color"][0] if "color" in enc and chart.type not in NO_LEGEND else None


# ---- Dashboard -------------------------------------------------------------------------------


def row_px(spec: Spec) -> int:
    """One grid row in the workbook, in pixels: the row and the gap under it."""
    return spec.grid.row_height + GRID_GAP_PX


def pages(spec: Spec) -> list[tuple[int, int]]:
    """The dashboard's pages as (first grid row, end row), cut between rows of charts so each
    is at most PAGE_PX high (a band of charts taller than that is a page of its own)."""
    rows = _grid_rows(spec)
    limit = max(1, PAGE_PX // row_px(spec))
    boxes = [(p.col, p.row, p.w, p.h) for c in spec.charts if (p := c.position) is not None]
    cuts = [*_cuts(boxes, 0, rows, horizontal=True), rows]
    out, start = [], 0
    while start < rows:
        fitting = [c for c in cuts if start < c <= start + limit]
        end = fitting[-1] if fitting else next(c for c in cuts if c > start)
        out.append((start, end))
        start = end
    return out


def _page_spec(spec: Spec, start: int, end: int) -> Spec:
    """The charts on one page, moved up to its top."""
    charts = [
        c.model_copy(
            update={"position": c.position.model_copy(update={"row": c.position.row - start})}
        )
        for c in spec.charts
        if c.position is not None and start <= c.position.row < end
    ]
    return spec.model_copy(update={"charts": charts})


def _grid_rows(spec: Spec) -> int:
    return max((c.position.row + c.position.h for c in spec.charts if c.position), default=1)


Box = tuple[int, int, int, int]  # col, row, w, h in grid cells


def _cuts(boxes: list[Box], start: int, end: int, horizontal: bool) -> list[int]:
    """Grid lines strictly inside (start, end) that no chart crosses."""
    lines = set()
    for col, row, w, h in boxes:
        lo, size = (row, h) if horizontal else (col, w)
        lines.update((lo, lo + size))
    crossed = {
        line
        for col, row, w, h in boxes
        for line in range(*((row + 1, row + h) if horizontal else (col + 1, col + w)))
    }
    return sorted(line for line in lines if start < line < end and line not in crossed)


class _Tiler:
    """Charts on the grid as nested rows and columns (Tableau's tiled layout), so the dashboard
    can resize with the window. Gaps become blank zones. A layout that can't be cut into rows
    and columns (charts in a pinwheel) keeps those charts floating in their area.

    Tableau doesn't keep a tiled zone's stored size when the window changes: it hands space out
    by each sheet's content, so a pie row or a small heatmap shrinks to a sliver (seen in
    Tableau Desktop 2026.3). Every row and column container therefore distributes its space
    evenly; a part smaller than its biggest sibling (a KPI row above chart rows, a 4-column
    chart next to an 8-column one) keeps its grid size in pixels, and the rest share the rest.
    """

    def __init__(
        self,
        spec: Spec,
        names: dict[str, str],
        legends: dict[str, str | None] | None = None,
        sparks: dict[str, str] | None = None,
    ) -> None:
        self.legends = legends or {}
        self.sparks = sparks or {}
        self.columns = spec.grid.columns
        self.rows = _grid_rows(spec)
        self.row_px = row_px(spec)
        self.col_px = REFERENCE_WIDTH // spec.grid.columns
        self.names = names
        self.charts = {c.id: c.position for c in spec.charts if c.position is not None}
        self.next_id = 2

    def _attrs(self, box: Box) -> dict[str, Any]:
        col, row, w, h = box
        self.next_id += 1
        return {
            "h": round(h * ZONE_SCALE / self.rows),
            "id": self.next_id - 1,
            "w": round(w * ZONE_SCALE / self.columns),
            "x": round(col * ZONE_SCALE / self.columns),
            "y": round(row * ZONE_SCALE / self.rows),
        }

    def place(
        self, parent: etree._Element, box: Box, ids: list[str], extra: dict[str, Any] | None = None
    ) -> None:
        col, row, w, h = box
        extra = extra or {}
        inside = {i: self.charts[i] for i in ids}
        if not inside:
            _sub(parent, "zone", {**self._attrs(box), **extra, "type-v2": "empty"})
            return
        if len(inside) == 1:
            ((chart_id, p),) = inside.items()
            if (p.col, p.row, p.w, p.h) == box:
                self._sheet(parent, box, extra, chart_id)
                return
        spans = [(p.col, p.row, p.w, p.h) for p in inside.values()]
        for horizontal in (True, False):
            lo_edge, hi_edge = (row, row + h) if horizontal else (col, col + w)
            lines = _cuts(spans, lo_edge, hi_edge, horizontal)
            if not lines:
                continue
            # Rows stack vertically ("vert"); columns sit side by side ("horz").
            edges = [lo_edge, *lines, hi_edge]
            parts = []
            for lo, hi in zip(edges, edges[1:], strict=False):
                box_part = (col, lo, w, hi - lo) if horizontal else (lo, row, hi - lo, h)
                members = [
                    i for i, p in inside.items()
                    if (lo <= p.row < hi if horizontal else lo <= p.col < hi)
                ]  # fmt: skip
                parts.append((lo, hi, box_part, members))
            self._flow(parent, box, extra, horizontal, parts)
            return
        # Not cuttable: the charts float in this area.
        area = _sub(parent, "zone", {**self._attrs(box), **extra, "type-v2": "layout-basic"})
        for chart_id, p in inside.items():
            _sub(area, "zone", {**self._attrs((p.col, p.row, p.w, p.h)), "floating": "true",
                                "name": self.names[chart_id], "show-title": "true"})  # fmt: skip

    def _sheet(self, parent: etree._Element, box: Box, extra: dict[str, Any], chart_id: str):
        """A chart's zone; with its color legend at the right (LEGEND_PX wide) if it has one."""
        name = self.names[chart_id]
        legend = self.legends.get(chart_id)
        spark = self.sparks.get(chart_id)
        if spark is not None:
            # A number card with its trend: the number on the left, the line on the right.
            pair = _sub(parent, "zone", {**self._attrs(box), **extra, "param": "horz",
                                         "type-v2": "layout-flow",
                                         "layout-strategy-id": "distribute-evenly"})  # fmt: skip
            outer = self._attrs(box)
            half = outer["w"] // 2
            _sub(pair, "zone", {**outer, "name": name, "show-title": "true", "w": half})
            _sub(pair, "zone", {**self._attrs(box), "name": spark, "show-title": "false",
                                "w": outer["w"] - half, "x": outer["x"] + half})  # fmt: skip
            return
        if legend is None:
            _sub(parent, "zone", {**self._attrs(box), **extra, "name": name, "show-title": "true"})
            return
        pair = _sub(parent, "zone", {**self._attrs(box), **extra, "param": "horz",
                                     "type-v2": "layout-flow"})  # fmt: skip
        outer = self._attrs(box)
        legend_w = min(round(LEGEND_PX * ZONE_SCALE / REFERENCE_WIDTH), outer["w"] // 2)
        _sub(pair, "zone", {**outer, "name": name, "show-title": "true",
                            "w": outer["w"] - legend_w})  # fmt: skip
        _sub(pair, "zone", {
            **self._attrs(box), "fixed-size": LEGEND_PX, "is-fixed": "true", "name": name,
            "pane-specification-id": 0, "param": legend, "type-v2": "color",
            "w": legend_w, "x": outer["x"] + outer["w"] - legend_w,
        })  # fmt: skip

    def _flow(self, parent: etree._Element, box: Box, extra: dict[str, Any], horizontal: bool,
              parts: list[tuple[int, int, Box, list[str]]]) -> None:  # fmt: skip
        """A row or column container. Equal parts share the space evenly; a part smaller than
        the biggest keeps its grid size in pixels, and runs of biggest parts next to each other
        go in an even container of their own (Tableau won't mix the two in one container)."""
        sizes = [hi - lo for lo, hi, _, _ in parts]
        biggest = max(sizes)
        even = {"layout-strategy-id": "distribute-evenly"}
        param = {"param": "vert" if horizontal else "horz", "type-v2": "layout-flow"}
        if min(sizes) == biggest:
            flow = _sub(parent, "zone", {**self._attrs(box), **extra, **even, **param})
            for _, _, part, members in parts:
                self.place(flow, part, members)
            return
        flow = _sub(parent, "zone", {**self._attrs(box), **extra, **param})
        unit_px = self.row_px if horizontal else self.col_px
        index = 0
        while index < len(parts):
            lo, hi, part, members = parts[index]
            if hi - lo < biggest:
                fixed = {"fixed-size": (hi - lo) * unit_px, "is-fixed": "true"}
                self.place(flow, part, members, fixed)
                index += 1
                continue
            run = [parts[index]]
            while index + len(run) < len(parts) and (
                parts[index + len(run)][1] - parts[index + len(run)][0] == biggest
            ):
                run.append(parts[index + len(run)])
            index += len(run)
            if len(run) == 1:
                self.place(flow, part, members)
                continue
            first, last = run[0][2], run[-1][2]
            span: Box = (
                (first[0], first[1], first[2], last[1] + last[3] - first[1])
                if horizontal
                else (first[0], first[1], last[0] + last[2] - first[0], first[3])
            )
            group = _sub(flow, "zone", {**self._attrs(span), **even, **param})
            for _, _, sub_part, sub_members in run:
                self.place(group, sub_part, sub_members)


def _dashboard(parent: etree._Element, spec: Spec, names: dict[str, str],
               legends: dict[str, str | None], title: str,
               sparks: dict[str, str] | None = None) -> str:  # fmt: skip
    """One page: a dashboard that fills the window, laid out like the grid (see _Tiler)."""
    dash = _sub(parent, "dashboard", {"name": title})
    style = _sub(dash, "style")
    if spec.theme.background != "light":
        rule = _sub(style, "style-rule", {"element": "table"})
        _sub(rule, "format", {"attr": "background-color",
                              "value": BACKGROUNDS[spec.theme.background][0]})  # fmt: skip
    _sub(dash, "size", {"sizing-mode": "automatic"})
    zones = _sub(dash, "zones")
    root = _sub(zones, "zone", {"h": ZONE_SCALE, "id": 1, "type-v2": "layout-basic",
                                "w": ZONE_SCALE, "x": 0, "y": 0})  # fmt: skip
    tiler = _Tiler(spec, names, legends, sparks)
    tiler.place(root, (0, 0, spec.grid.columns, tiler.rows), list(tiler.charts))
    _sub(dash, "simple-id", {"uuid": stable_uuid(spec.dataset_id, "dashboard", title)})
    return title


def sheet_name(title: str, taken: set[str]) -> str:
    base = " ".join(title.split())[:90] or "Sheet"
    name, n = base, 2
    while name.casefold() in {t.casefold() for t in taken}:
        name, n = f"{base} ({n})", n + 1
    return name


def build_twb(
    spec: Spec,
    profile: dict[str, Any] | None = None,
    *,
    caption: str = "",
    hyper_path: str = "",
    sources: list[Source] | None = None,
) -> tuple[bytes, dict[str, str], str]:
    """The workbook XML, the sheet name per chart id, and the dashboard's name.

    ``sources`` lists the dashboard's data files; a one-file dashboard can pass ``profile``,
    ``caption`` and ``hyper_path`` instead."""
    if sources is None:
        assert profile is not None
        sources = [Source(FIRST_SOURCE, profile, caption, hyper_path)]
    # Calculated fields and field settings (docs/spec.md section 5.5) become columns' formulas,
    # captions, formats and roles.
    shown = fields.effective(spec, {s.key: s.profile for s in sources})
    sources = [Source(s.key, shown[s.key], s.caption, s.hyper_path) for s in sources]
    by_key = {s.key: s for s in sources}
    root = etree.Element(
        "workbook",
        {
            "source-build": SOURCE_BUILD,
            # Numbers group as the preview shows them (23,640,042), whatever the computer's
            # own locale (an Indian one shows 2,36,40,042).
            "locale": "en_US",
            "source-platform": "win",
            "version": WORKBOOK_VERSION,
        },  # fmt: skip
        nsmap={"user": USER_NS},
    )
    manifest = _sub(root, "document-format-change-manifest")
    for feature in FORMAT_FEATURES:
        _sub(manifest, feature)
    _sub(root, "preferences")
    datasources = _sub(root, "datasources")
    ds_names = {s.key: _datasource(datasources, spec, s) for s in sources}

    names: dict[str, str] = {}
    for chart in spec.charts:
        names[chart.id] = sheet_name(chart.title, set(names.values()))
    worksheets = _sub(root, "worksheets")
    legends = {
        chart.id: _worksheet(
            worksheets, spec, chart, names[chart.id], ds_names[chart.source],
            by_key[chart.source].caption, by_key[chart.source].cols,
        )
        for chart in spec.charts
    }  # fmt: skip
    # A number card with a trend (docs/spec.md 5.7) gets a second sheet: the trend line, its
    # axes hidden, next to the number on the dashboard.
    sparks: dict[str, str] = {}
    for chart in spec.charts:
        if chart.type == "kpi" and chart.x is not None:
            sparks[chart.id] = sheet_name(f"{names[chart.id]} trend",
                                          set(names.values()) | set(sparks.values()))  # fmt: skip
            line = chart.model_copy(update={"type": "line", "title": chart.title})
            src = by_key[chart.source]
            _worksheet(worksheets, spec, line, sparks[chart.id], ds_names[chart.source],
                       src.caption, src.cols, spark=True)  # fmt: skip
    dashboards = _sub(root, "dashboards")
    taken = set(names.values()) | set(sparks.values())
    # One Tableau dashboard tab per page (named after it; a single unnamed page keeps the
    # dashboard's title), and a tall page is split again so no chart is squeezed. An empty
    # page has nothing to show and is left out.
    page_specs: list[Spec] = []
    titles: list[str] = []
    for page in spec.page_list():
        on_page = spec.model_copy(update={"charts": spec.charts_on(page.id)})
        if not on_page.charts:
            continue
        base = page.name if spec.pages else spec.title
        for n, (start, end) in enumerate(pages(on_page), start=1):
            wanted = base if n == 1 else f"{base} ({n})"
            title = sheet_name(wanted, taken | set(titles))
            part = _page_spec(on_page, start, end)
            page_specs.append(part)
            titles.append(_dashboard(dashboards, part, names, legends, title, sparks))
    dashboard = titles[0]

    windows = _sub(root, "windows", {"source-height": 30})
    for title, page in zip(titles, page_specs, strict=True):
        window = _sub(windows, "window", {"class": "dashboard", "maximized": "true",
                                          "name": title})  # fmt: skip
        viewpoints = _sub(window, "viewpoints")
        for chart in page.charts:
            vp = _sub(viewpoints, "viewpoint", {"name": names[chart.id]})
            _sub(vp, "zoom", {"type": ZOOM.get(chart.type, "entire-view")})
            if chart.id in sparks:
                vp = _sub(viewpoints, "viewpoint", {"name": sparks[chart.id]})
                _sub(vp, "zoom", {"type": "entire-view"})
        _sub(window, "active", {"id": -1})
        _sub(window, "simple-id", {"uuid": stable_uuid(spec.dataset_id, "window", title)})
    for sheet in [*names.values(), *sparks.values()]:
        w = _sub(windows, "window", {"class": "worksheet", "hidden": "true", "name": sheet})
        strip = _sub(_sub(_sub(w, "cards"), "edge", {"name": "left"}), "strip", {"size": 160})
        for card in ("pages", "filters", "marks"):
            _sub(strip, "card", {"type": card})
        _sub(w, "simple-id", {"uuid": stable_uuid(spec.dataset_id, "window", sheet)})

    xml = etree.tostring(root, xml_declaration=True, encoding="utf-8", pretty_print=True)
    return xml, names, dashboard
