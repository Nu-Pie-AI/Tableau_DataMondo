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

import copy
import hashlib
import uuid
from dataclasses import dataclass
from typing import Any

from lxml import etree

from app.tableau_builder import fields, query
from app.tableau_builder.spec import (
    BACKGROUNDS,
    FIRST_SOURCE,
    PARTS_TYPES,
    RAMPS,
    TITLE_SIZES,
    Chart,
    Filter,
    Parameter,
    Spec,
    page_and_card,
    palette_of,
    ramp_of,
)
from app.tableau_builder.spec import CARD_COLORS as SPEC_CARD_COLORS

USER_NS = "http://www.tableausoftware.com/xml/user"
# Written the way Tableau writes its own workbooks (checked against the Superstore sample that
# ships with Tableau 2026.3): format version 18.1, no original-version, and the format features
# used listed one by one. Version 26.1 with <ManifestByVersion/> turns on every newer feature,
# each with required attributes we don't write, and Tableau 2026.3 refuses to open it
# (error D2E8DA72). Checked by opening the result in Tableau Desktop 2026.3, 14 Dec 2026.
WORKBOOK_VERSION = "18.1"
FORMAT_FEATURES = (
    # Rounded corners on dashboard zones (zone-style corner-radius), as Tableau 2026 writes it:
    # without it Tableau refuses the workbook ("value 'corner-radius' not in enumeration").
    "_.fcp.DashboardRoundedCorners.true...DashboardRoundedCorners",
    "SheetIdentifierTracking",  # <simple-id> on sheets
    "SortTagCleanup",  # <computed-sort>
    "WindowsPersistSimpleIdentifiers",
)
SOURCE_BUILD = "0.0.0 (0000.0.0.0)"
# A grid row in the workbook is the spec's row height plus the preview's gap between cards, so
# each chart gets the height it has on screen. A dashboard taller than one screen is cut into
# pages, one Tableau dashboard tab each ("Title", "Title (2)", ...), between rows of charts: a
# page is at most PAGE_PX high, or one band of charts that can't be cut. Each page is at least
# as tall as the preview draws it and grows to fill the window (see page_size). Squeezing every
# chart into one window crushed them; a page fixed at its own height left the window half empty.
GRID_GAP_PX = 12  # frontend/src/styles.css .grid gap
PAGE_PX = 760
REFERENCE_WIDTH = 1200  # the width pies and fixed columns are sized for
SCREEN_PX = (3840, 1080)  # the most a page grows to: a 4K-wide, full-HD-tall window
MIN_WIDTH_PX = 800  # narrower windows scroll sideways
# Chart titles as the preview shows them (14 px semibold), not Tableau's large light default.
TITLE_RUN = {"bold": "true", "fontsize": "11"}
# The designed look, as the screen draws it (frontend/src/styles.css .card): each chart on a
# rounded card without a border, on a grey page under a title bar, in Tableau's own font
# (installed with every copy of Tableau), with no grid, axis or table lines, values on the
# bars and big numbers shortened (204.1K). The page, card colors, corners and outline are the
# theme's (spec.page_and_card).
FONT = "Tableau Book"
CARD_COLORS = SPEC_CARD_COLORS
CARD_MARGIN_PX = 6  # around a card: half the gap between two cards
CARD_PADDING_PX = 12  # inside a card, around its chart
TITLE_BAR_PX = 56
# A number card's number: at most NUMBER_PX, smaller in a narrow card so it fits. A digit in
# Tableau Book is about NUMBER_EM of the size wide; Tableau keeps NUMBER_INSET_PX round it.
NUMBER_PX, NUMBER_MIN_PX, NUMBER_EM, NUMBER_INSET_PX = 28, 14, 0.72, 20
# A top / bottom filter's ranking, as Tableau writes the aggregate in a formula.
TOP_FUNC = {"sum": "SUM", "avg": "AVG", "count": "COUNT", "countd": "COUNTD", "min": "MIN",
            "max": "MAX"}  # fmt: skip
TREND_PX = 44  # a number card's trend line, under its number
INK = {"light": "#1f2937", "dark": "#f3f4f6"}  # a number card's number
MUTED = {"light": "#6b7280", "dark": "#9aa1ab"}  # labels: a number card's name, axis labels
AXIS_CHARTS = ("bar", "bar_horizontal", "bar_stacked", "line", "area", "scatter", "histogram")
LABELED_BARS = ("bar", "bar_horizontal")  # one series: each bar shows its value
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
    "donut": "Pie", "treemap": "Square", "bubble": "Circle", "histogram": "Bar",
}  # fmt: skip
# Fields the workbook adds for some charts (docs/spec.md 5.3), hidden from the Data pane: a
# histogram's bins, and the zero a donut's two pies sit on (Tableau's dual-axis donut).
DONUT_ZERO = "Donut zero"
DONUT_HOLE = 0.55  # the hole's share of the pie's width, as the preview draws it


def bin_column(field: str) -> str:
    return f"{field} (bin)"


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
BUBBLE_FILL = 0.4  # the largest packed bubble's width, as a share of its zone's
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
# docs/spec.md section 5.8, as Tableau writes them (its Superstore and World Indicators samples).
CALC_PREFIX = {"pct_total": "pcto", "rank": "rank", "running_total": "cum", "pct_diff": "pcdf"}
CALC_TYPE = {"pct_total": "PctTotal", "rank": "Rank", "running_total": "CumTotal",
             "pct_diff": "PctDiff"}  # fmt: skip
LINE_FORMULA = {
    "average": "average", "median": "median", "min": "min", "max": "max",
    "constant": "constant", "parameter": "average", "quartiles": "quantiles",
}  # fmt: skip
CONTROL_MODE = {"dropdown": "dropdown", "multi": "checkdropdown", "radio": "radiolist"}
FILTER_GROUP_BASE = 1000  # dashboard filter n links its copies on every sheet: filter-group
CONTROLS_PX = 64  # the strip of filter and parameter cards above the charts
PHONE_PX = {"kpi": 120}  # a chart's height in the phone layout; others PHONE_CHART_PX
PHONE_CHART_PX = 300
PARAMETERS = "Parameters"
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
    calc: str | None = None  # a table calculation on it (docs/spec.md section 5.8)
    order: str = ""  # the field the table calculation runs along

    @property
    def key(self) -> str:
        return {"nominal": "nk", "ordinal": "ok", "quantitative": "qk"}[self.kind]

    @property
    def name(self) -> str:
        head = f"{CALC_PREFIX[self.calc]}:" if self.calc else ""
        return "[" + f"{head}{self.prefix}:{self.field}:{self.key}".replace("]", "]]") + "]"


class Sheet:
    """Collects what one worksheet refers to, so its dependencies list exactly that."""

    def __init__(self, ds: str, cols: dict[str, dict[str, Any]]) -> None:
        self.ds = ds
        self.cols = cols
        self.instances: dict[str, Instance] = {}
        self.y_ref = ""
        self.y2_ref: str | None = None
        self.donut: tuple[str, str] | None = None  # a donut's two zero measures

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

    def measure(self, field: str, agg: str, calc: str | None = None, order: str = "") -> str:
        if agg == "none":
            return self.ref(Instance(field, "None", "none", "quantitative"))
        return self.ref(Instance(field, AGG_DERIVATION[agg], AGG_PREFIX[agg], "quantitative",
                                 calc, order))  # fmt: skip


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


def _filter(view: etree._Element, sheet: Sheet, f: Filter, group: int | None = None) -> str:
    """Adds one filter to the view; answers the filtered column's reference (for slices).

    ``group``: a dashboard filter's number, the same on every sheet, so one filter card on
    the dashboard changes them all (Tableau's filter-group)."""
    col = sheet.cols[f.field]
    linked = {"filter-group": group} if group is not None else {}
    if f.op in ("top", "bottom"):
        # Tableau's Top filter, as it saves it: the field's members ordered by the
        # aggregate, and the first (top) or last (bottom) n of them kept.
        column = sheet.ref(Instance(f.field, "None", "none", "nominal"))
        level = column.split("].", 1)[1]
        el = _sub(view, "filter", {"class": "categorical", "column": column, **linked})
        end = _sub(el, "groupfilter", {
            "count": f.n, "end": f.op, "function": "end", "units": "records",
            f"{{{USER_NS}}}ui-marker": "end", f"{{{USER_NS}}}ui-top-by-field": "true",
        })  # fmt: skip
        order = _sub(end, "groupfilter", {
            "direction": "DESC", "expression": f"{TOP_FUNC[f.agg or 'sum']}({bracket(f.by or '')})",
            "function": "order", f"{{{USER_NS}}}ui-marker": "order",
        })  # fmt: skip
        _sub(order, "groupfilter", {
            "function": "level-members", "level": level,
            f"{{{USER_NS}}}ui-enumeration": "all", f"{{{USER_NS}}}ui-marker": "enumerate",
        })  # fmt: skip
        return column
    if f.op in ("in", "not_in"):
        column = sheet.ref(Instance(f.field, "None", "none", "nominal"))
        level = column.split("].", 1)[1]
        el = _sub(view, "filter", {"class": "categorical", "column": column, **linked})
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
    el = _sub(view, "filter", {"class": "quantitative", "column": column, **linked,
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
    enc: dict[str, list[str]] = {}
    color = chart.color.field
    if color and t not in ("kpi", "map", "pie", "heatmap", "table"):
        enc["color"] = [sheet.dim(color)]
    x_field = chart.x.field if chart.x else None
    part = chart.x.date_part if chart.x else None
    if chart.calc and x_field is not None and t != "scatter":
        # The table calculation runs along the chart's category (Tableau's "Specific
        # Dimensions" on it), in its sort order: the marks' order in the preview.
        along = sheet.dim(x_field, part, continuous=t in ("line", "area"))
        y = sheet.measure(chart.y.field, chart.y.agg, chart.calc, along)
    else:
        y = sheet.measure(chart.y.field, chart.y.agg)
    sheet.y_ref = y
    sheet.y2_ref = None
    if chart.tooltip:
        tips = []
        for name in chart.tooltip:
            if name in sheet.cols:
                agg = "none" if t == "scatter" else query.tooltip_agg(sheet.cols[name])
                tips.append(sheet.measure(name, agg))
        if tips:
            enc["tooltip"] = tips

    if t == "kpi":
        enc["text"] = [y]
        return "", "", enc, None
    assert x_field is not None
    rows_y = y
    if chart.y2 is not None and t in ("bar", "line", "area"):
        # A second measure on its own axis: Tableau's dual axis, two panes folded together.
        sheet.y2_ref = sheet.measure(chart.y2.field, chart.y2.agg)
        rows_y = f"({y} + {sheet.y2_ref})"
    if t in ("bar", "bar_stacked"):
        return rows_y, sheet.dim(x_field, part), enc, None
    if t == "bar_horizontal":
        return sheet.dim(x_field, part), y, enc, None
    if t in ("line", "area"):
        return rows_y, sheet.dim(x_field, part, continuous=True), enc, None
    if t == "scatter":
        return y, sheet.measure(x_field, "none"), enc, None
    if t == "pie":
        enc["color"] = [sheet.dim(x_field, part)]
        enc["wedge-size"] = [y]
        enc["text"] = [y]  # Tableau's Label shelf
        return "", "", enc, None
    if t == "donut":
        # Tableau's donut: two pies on a dual axis over a zero, the second a smaller circle in
        # the card's color that makes the hole (its panes are written with the sheet's style).
        enc["color"] = [sheet.dim(x_field, part)]
        enc["wedge-size"] = [y]
        enc["text"] = [y]
        sheet.donut = (sheet.measure(DONUT_ZERO, "avg"), sheet.measure(DONUT_ZERO, "min"))
        return f"({sheet.donut[0]} + {sheet.donut[1]})", "", enc, None
    if t in ("treemap", "bubble"):
        # Marks sized by the measure and colored by the category; Tableau lays them out.
        enc["color"] = [sheet.dim(x_field, part)]
        enc["size"] = [y]
        enc["text"] = [sheet.dim(x_field, part), y]
        return "", "", enc, None
    if t == "histogram":
        return y, sheet.dim(bin_column(x_field)), enc, None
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


def pie_size(spec: Spec, chart: Chart, fill: float = PIE_FILL) -> str:
    """The mark size that makes a pie fill its dashboard zone (see PIE_DIAMETERS); with
    ``fill`` BUBBLE_FILL, the largest of packed bubbles, so all of them fit."""
    p = chart.position
    assert p is not None
    width = p.w * REFERENCE_WIDTH / spec.grid.columns - LEGEND_PX  # a pie has a legend
    height = p.h * row_px(spec) - PIE_TITLE_PX
    size = _size_for_diameter(fill * min(width, height))
    low, high = PIE_SIZES
    return f"{min(max(size, low), high):.2f}"


def title_run(spec: Spec) -> dict[str, str]:
    """A chart title as the preview draws it: bold, the theme's size (and color on dark)."""
    run = {**TITLE_RUN, "fontname": FONT, "fontsize": str(TITLE_SIZES[spec.theme.font_size])}
    if spec.theme.background != "light":
        run["fontcolor"] = BACKGROUNDS[spec.theme.background][1]
    return run


def short_format(value: float | None, col: dict[str, Any] | None) -> str | None:
    """A number card's format in thousands, millions or billions (204,114 reads 204.1K), so
    the number reads at a glance; none for a small number or a percent."""
    if value is None or (col or {}).get("format") == "percent":
        return None
    for limit, commas, unit in ((1e9, ",,,", "B"), (1e6, ",,", "M"), (1e4, ",", "K")):
        if abs(value) >= limit:
            body = f"#,##0{commas}.0{unit}"  # Tableau's own way: #,##0,,.0M
            return f"n{body};-{body}"
    return None


def number_text(value: float | None, col: dict[str, Any] | None) -> str:
    """A number card's number as it will read (204.1K, 4,612, 25.0%); a typical one when the
    value isn't known."""
    if value is None:
        return "000.0K"
    fmt = (col or {}).get("format")
    if fmt == "percent":
        return f"{value * 100:,.1f}%"
    for limit, per, unit in ((1e9, 1e9, "B"), (1e6, 1e6, "M"), (1e4, 1e3, "K")):
        if abs(value) >= limit:
            return f"{value / per:,.1f}{unit}"
    return f"{value:,.2f}" if fmt == "decimal" else f"{value:,.0f}"


def number_size(spec: Spec, chart: Chart, text: str) -> int:
    """The size that fits a number card's number in its card: Tableau prints ### for a number
    wider than its place. NUMBER_PX at most, NUMBER_MIN_PX at least."""
    p = chart.position
    if p is None:
        return NUMBER_PX
    room = p.w * REFERENCE_WIDTH / spec.grid.columns - 2 * (CARD_MARGIN_PX + CARD_PADDING_PX)
    room -= NUMBER_INSET_PX
    return int(max(NUMBER_MIN_PX, min(NUMBER_PX, room / (len(text) * NUMBER_EM))))


def _rule(style: etree._Element, element: str) -> etree._Element:
    """The style's rule for ``element``, made on first use (one rule per element)."""
    for rule in style.iterfind("style-rule"):
        if rule.get("element") == element:
            return rule
    return _sub(style, "style-rule", {"element": element})


def _colors_on_datasources(root: etree._Element) -> None:
    """Moves each sheet's category colors onto its data source, where Tableau reads them: a
    color map on a worksheet is ignored, and Tableau draws its own default colors. Tableau's
    own workbooks keep them in the data source's style, the field named without the data
    source, and declare that field's instance on the data source too (else Tableau can't tie
    the colors to it). Charts coloring one field give it the same colors (the theme's, values
    sorted)."""
    by_source: dict[str, dict[str, etree._Element]] = {}
    instances: dict[str, dict[str, etree._Element]] = {}
    for enc in root.iterfind("worksheets/worksheet/table/style/style-rule/encoding"):
        field = enc.get("field") or ""
        if enc.get("attr") != "color" or enc.get("type") != "palette" or "].[" not in field:
            continue
        ds, local = field[1:].split("].", 1)
        rule = enc.getparent()
        sheet = rule.getparent().getparent().getparent()  # style-rule / style / table / sheet
        rule.remove(enc)
        if len(rule) == 0:
            rule.getparent().remove(rule)
        enc.set("field", local)
        by_source.setdefault(ds, {}).setdefault(local, enc)
        deps = sheet.find(f"table/view/datasource-dependencies[@datasource='{ds}']")
        found = deps.find(f"column-instance[@name='{local}']") if deps is not None else None
        if found is not None:
            instances.setdefault(ds, {}).setdefault(local, copy.deepcopy(found))
    for ds, encodings in by_source.items():
        source = root.find(f"datasources/datasource[@name='{ds}']")
        if source is None:
            continue
        style = etree.Element("style")
        rule = _sub(style, "style-rule", {"element": "mark"})
        for enc in encodings.values():
            rule.append(enc)
        # After the layout and before semantic-values, as the schema orders them; the
        # instances after the columns.
        layout = source.find("layout")
        layout.addnext(style)
        for instance in instances.get(ds, {}).values():
            layout.addprevious(instance)


def _with_chart_columns(spec: Spec, src: Source) -> Source:
    """The source with the fields its charts need besides the data's: a histogram's bins
    (the same width as the preview's, query.bin_size) and a donut's zero."""
    cols = {c["name"]: c for c in src.profile["columns"]}
    extra: dict[str, dict[str, Any]] = {}
    for chart in spec.charts:
        if chart.source != src.key or chart.x is None:
            continue
        if chart.type == "histogram" and chart.x.field in cols:
            size = query.bin_size(cols[chart.x.field])
            name = bin_column(chart.x.field)
            extra[name] = {
                "name": name,
                "type": "number",
                "role": "dimension",
                "hidden": True,
                "formula": f"FLOOR({bracket(chart.x.field)} / {size!r}) * {size!r}",
            }
        if chart.type == "donut":
            extra[DONUT_ZERO] = {"name": DONUT_ZERO, "type": "number", "role": "measure",
                                 "hidden": True, "formula": "0"}  # fmt: skip
    extra = {k: v for k, v in extra.items() if k not in cols}
    if not extra:
        return src
    profile = {**src.profile, "columns": [*src.profile["columns"], *extra.values()]}
    return Source(src.key, profile, src.caption, src.hyper_path)


def _color_values(chart: Chart, cols: dict[str, dict[str, Any]]) -> list[str]:
    """A category's values in the preview's color order, written as Tableau buckets; none
    when the profile doesn't list them all (Tableau then follows the palette alone)."""
    by_x = chart.type in PARTS_TYPES
    field = chart.x.field if by_x and chart.x else chart.color.field
    if by_x and chart.x and chart.x.date_part:
        return []
    col = cols.get(field or "")
    top = (col or {}).get("top_values") or []
    if not col or col.get("type") != "text" or not top or len(top) < (col.get("distinct") or 0):
        return []
    return [_literal(v, col) for v in sorted(str(t["value"]) for t in top)]


def _worksheet(parent: etree._Element, spec: Spec, chart: Chart, name: str, ds: str,
               caption: str, cols: dict[str, dict[str, Any]],
               spark: bool = False, number_format: str | None = None,
               number_px: int = NUMBER_PX) -> str | None:  # fmt: skip
    """Writes the sheet; answers the column its color legend shows, if the preview has one.

    ``spark``: a number card's trend line (docs/spec.md 5.7), with its axes hidden.
    ``number_format``: a number card's shortened format (see short_format); ``number_px``
    its size (see number_size)."""
    sheet = Sheet(ds, cols)
    ws = _sub(parent, "worksheet", {"name": name})
    layout = _sub(ws, "layout-options")
    title = _sub(_sub(layout, "title"), "formatted-text")
    run = title_run(spec)
    if chart.type == "kpi":
        # A number card's name: small and grey above its big number.
        run = {"fontcolor": MUTED[spec.theme.background], "fontname": FONT,
               "fontsize": run["fontsize"]}  # fmt: skip
    _sub(title, "run", run, text=chart.title)
    table = _sub(ws, "table")
    view = _sub(table, "view")
    _sub(_sub(view, "datasources"), "datasource", {"caption": caption, "name": ds})
    if chart.type == "map":
        # Tableau's background map, as its own map sheets ask for it; without it the marks sit on
        # empty latitude and longitude axes.
        _sub(_sub(view, "mapsources"), "mapsource", {"name": "Tableau"})
    deps = _sub(view, "datasource-dependencies", {"datasource": ds})

    rows, columns, enc, _ = _shelves(chart, sheet)
    groups = {id(f): FILTER_GROUP_BASE + n for n, f in enumerate(spec.filters)}
    applies = [f for f in spec.filters if f.source == chart.source] + chart.filters
    slices = [_filter(view, sheet, f, groups.get(id(f))) for f in applies]
    # Sort: by the measure (computed) or by the category itself (alphabetic).
    if chart.sort is not None and chart.x is not None and chart.type not in ("kpi", "scatter"):
        # One field each: a table's nested rows "(A / B)" are two fields, and a sort names one.
        refs = [r for shelf in (rows, columns) for r in shelf.strip("()").split(" / ") if r]
        x_ref = next((r for r in (*refs, *enc.get("color", [])) if chart.x.field in r), None)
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
        ci = _sub(deps, "column-instance", {"column": bracket(inst.field),
                                            "derivation": inst.derivation, "name": inst.name,
                                            "pivot": "key", "type": inst.kind})  # fmt: skip
        if inst.calc:
            _table_calc(ci, inst)
    # The view's children must follow the schema's order: dependencies right after the
    # datasources (and the map source, on a map).
    view.remove(deps)
    view.insert(2 if view.find("mapsources") is not None else 1, deps)
    used_params = _parameters_of(spec, chart, [cols[f] for f in used])
    if used_params:
        # Formulas and reference lines reading parameters: the sheet lists them too.
        view.find("datasources").append(etree.Element("datasource", {"name": PARAMETERS}))
        param_deps = etree.Element("datasource-dependencies", {"datasource": PARAMETERS})
        for param in used_params:
            _parameter_column(param_deps, param)
        view.insert(list(view).index(deps) + 1, param_deps)

    style = _sub(table, "style")
    background = spec.theme.background
    if spark:
        rule = _rule(style, "axis")
        for scope, ref in (("rows", rows), ("cols", columns)):
            _sub(rule, "format", {"attr": "display", "class": "0", "field": ref,
                                  "scope": scope, "value": "false"})  # fmt: skip
    if sheet.donut:
        # The two zeros share one place (a dual axis) and their axes don't show.
        rule = _rule(style, "axis")
        _sub(rule, "encoding", {"attr": "space", "class": "0", "field": sheet.donut[1],
                                "field-type": "quantitative", "fold": "true", "scope": "rows",
                                "type": "space"})  # fmt: skip
        for ref in sheet.donut:
            _sub(rule, "format", {"attr": "display", "class": "0", "field": ref,
                                  "scope": "rows", "value": "false"})  # fmt: skip
    if sheet.y2_ref:
        # The second measure's axis folds onto the first's: a dual axis, each with its scale.
        rule = _rule(style, "axis")
        _sub(rule, "encoding", {"attr": "space", "class": "0", "field": sheet.y2_ref,
                                "field-type": "quantitative", "fold": "true", "scope": "rows",
                                "type": "space"})  # fmt: skip
    # No grid, zero, axis or table lines on any sheet (a number card's trend too), so the
    # marks stand out; axis labels in grey.
    if chart.type in AXIS_CHARTS and not spark:
        rule = _rule(style, "axis")
        _sub(rule, "format", {"attr": "color", "value": MUTED[background]})
        _sub(rule, "format", {"attr": "stroke-size", "value": "0"})
        _sub(rule, "format", {"attr": "line-visibility", "value": "off"})
        _sub(rule, "format", {"attr": "tick-color", "value": "#00000000"})
    for element in ("gridline", "zeroline", "table-div"):
        rule = _rule(style, element)
        for scope in ("rows", "cols"):
            _sub(rule, "format", {"attr": "stroke-size", "scope": scope, "value": "0"})
            _sub(rule, "format", {"attr": "line-visibility", "scope": scope,
                                  "value": "off"})  # fmt: skip
    if background != "light":
        # The theme's background and text, as the preview draws them.
        back, text = BACKGROUNDS[background]
        _sub(_rule(style, "table"), "format", {"attr": "background-color", "value": back})
        _sub(_rule(style, "worksheet"), "format", {"attr": "color", "value": text})
    elif spec.theme.card:
        # A card of the theme's own color: the sheet on it the same color.
        _sub(_rule(style, "table"), "format", {"attr": "background-color",
                                               "value": spec.theme.card.lower()})  # fmt: skip
    _sub(_rule(style, "worksheet"), "format", {"attr": "font-family", "value": FONT})
    if chart.type == "kpi":
        rule = _rule(style, "cell")
        _sub(rule, "format", {"attr": "text-align", "value": "center"})
        if number_format:
            _sub(rule, "format", {"attr": "text-format", "field": enc["text"][0],
                                  "value": number_format})  # fmt: skip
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
        colors = palette_of(spec.theme)
        # Each value pinned to the color the preview gives it (values sorted, palette in turn),
        # as Tableau's own workbooks write it: Tableau would otherwise go by its sort order.
        values = _color_values(chart, cols)
        for i, value in enumerate(values):
            _sub(_sub(coded, "map", {"to": colors[i % len(colors)]}), "bucket", text=value)
        if not values:
            palette = _sub(coded, "color-palette", {"custom": "true", "name": "",
                                                    "type": "regular"})  # fmt: skip
            for color in colors:
                _sub(palette, "color", text=color)
    panes = _sub(table, "panes")
    pane = _sub(panes, "pane", {"selection-relaxation-option": "selection-relaxation-allow"})
    _sub(_sub(pane, "view"), "breakdown", {"value": "auto"})
    _sub(pane, "mark", {"class": MARK[chart.type]})
    if enc:
        encodings = _sub(pane, "encodings")
        for channel in ("color", "size", "wedge-size", "text", "lod", "tooltip"):
            for column in enc.get(channel, []):
                _sub(encodings, channel, {"column": column})
    for index, line in enumerate(chart.lines):
        _reference_line(pane, sheet, line, index)
    if "color" not in enc and chart.type not in ("kpi", "table"):
        # One color: the chart's own, or the theme's first (the preview's default). The
        # pane's style comes after its encodings and lines, in the schema's order.
        rule = _sub(_sub(pane, "style"), "style-rule", {"element": "mark"})
        value = chart.color.value or palette_of(spec.theme)[0]
        _sub(rule, "format", {"attr": "mark-color", "value": value})
        if chart.type in LABELED_BARS and not sheet.y2_ref and not spark:
            # Each bar shows its value (labels that would overlap are left out).
            _sub(rule, "format", {"attr": "mark-labels-show", "value": "true"})
            _sub(rule, "format", {"attr": "mark-labels-cull", "value": "true"})
    if chart.type == "kpi":
        # The number: big and dark, under its grey name.
        rule = _sub(_sub(pane, "style"), "style-rule", {"element": "mark"})
        _sub(rule, "format", {"attr": "font-size", "value": str(number_px)})
        _sub(rule, "format", {"attr": "mark-color", "value": INK[background]})
    if chart.type == "pie":
        rule = _sub(_sub(pane, "style"), "style-rule", {"element": "mark"})
        _sub(rule, "format", {"attr": "size", "value": pie_size(spec, chart)})
    if chart.type in ("treemap", "bubble"):
        # Each mark names its category and value, where it fits.
        rule = _sub(_sub(pane, "style"), "style-rule", {"element": "mark"})
        _sub(rule, "format", {"attr": "mark-labels-show", "value": "true"})
        _sub(rule, "format", {"attr": "mark-labels-cull", "value": "true"})
        if chart.type == "bubble":
            _sub(rule, "format", {"attr": "size", "value": pie_size(spec, chart, BUBBLE_FILL)})
    if sheet.donut:
        _donut_panes(panes, spec, chart, enc, sheet.donut)
    if sheet.y2_ref:
        # One pane per measure: the chart's own mark, then the second measure as a line in
        # the theme's second color (the preview's).
        own_color = chart.color.value or palette_of(spec.theme)[0]
        for pane_id, (axis, mark, color) in enumerate(
            ((sheet.y_ref, MARK[chart.type], own_color),
             (sheet.y2_ref, "Line", palette_of(spec.theme)[1])), start=1,
        ):  # fmt: skip
            extra = _sub(panes, "pane", {"id": pane_id, "y-axis-name": axis,
                                         "selection-relaxation-option":
                                         "selection-relaxation-allow"})  # fmt: skip
            _sub(_sub(extra, "view"), "breakdown", {"value": "auto"})
            _sub(extra, "mark", {"class": mark})
            rule = _sub(_sub(extra, "style"), "style-rule", {"element": "mark"})
            _sub(rule, "format", {"attr": "mark-color", "value": color})
    _sub(table, "rows", text=rows or None)
    _sub(table, "cols", text=columns or None)
    _sub(ws, "simple-id", {"uuid": stable_uuid(spec.dataset_id, "sheet", name)})
    return enc["color"][0] if "color" in enc and chart.type not in NO_LEGEND else None


def _donut_panes(panes: etree._Element, spec: Spec, chart: Chart, enc: dict[str, list[str]],
                 zeros: tuple[str, str]) -> None:  # fmt: skip
    """A donut's two panes: the pie on the first zero, and on the second a circle in the
    card's color, smaller, that cuts the hole and shows the total."""
    size = float(pie_size(spec, chart))
    _, card = page_and_card(spec.theme)
    for pane_id, axis in enumerate(zeros, start=1):
        extra = _sub(
            panes,
            "pane",
            {
                "id": pane_id,
                "y-axis-name": axis,
                "selection-relaxation-option": "selection-relaxation-allow",
            },
        )
        _sub(_sub(extra, "view"), "breakdown", {"value": "auto"})
        _sub(extra, "mark", {"class": "Pie" if pane_id == 1 else "Circle"})
        encodings = _sub(extra, "encodings")
        channels = ("color", "wedge-size") if pane_id == 1 else ("text",)
        for channel in channels:
            for column in enc.get(channel, []):
                _sub(encodings, channel, {"column": column})
        rule = _sub(_sub(extra, "style"), "style-rule", {"element": "mark"})
        if pane_id == 1:
            _sub(rule, "format", {"attr": "size", "value": f"{size:.2f}"})
        else:
            _sub(rule, "format", {"attr": "mark-color", "value": card})
            _sub(rule, "format", {"attr": "size", "value": f"{size * DONUT_HOLE**2:.2f}"})
            _sub(rule, "format", {"attr": "mark-labels-show", "value": "true"})


def _table_calc(column_instance: etree._Element, inst: Instance) -> None:
    """A quick table calculation, addressed along the chart's category (docs/spec.md 5.8)."""
    attrs: dict[str, Any] = {"ordering-field": inst.order, "ordering-type": "Field",
                             "type": CALC_TYPE[inst.calc or ""]}  # fmt: skip
    if inst.calc == "rank":
        attrs["rank-options"] = "Competition,Descending"
    elif inst.calc == "pct_diff":
        attrs["diff-options"] = "Relative"
    elif inst.calc == "running_total":
        attrs["aggregation"] = "Sum"
    calc = _sub(column_instance, "table-calc", attrs)
    if inst.calc == "pct_diff":
        # Against the mark before, as Tableau's own "Percent Difference" writes it.
        _sub(_sub(calc, "address"), "value", text="-1")


def _reference_line(pane: etree._Element, sheet: Sheet, line: Any, index: int) -> None:
    """A reference line on the value axis, over the whole chart (Tableau's per-table scope):
    the preview's line_values (app/tableau_builder/query.py) gives the same values."""
    attrs: dict[str, Any] = {
        "axis-column": sheet.y_ref, "enable-instant-analytics": "false",
        "formula": LINE_FORMULA[line.kind], "id": f"refline{index}", "scope": "per-table",
        "value-column": sheet.y_ref, "z-order": index + 1,
    }  # fmt: skip
    if line.kind == "constant":
        attrs["value"] = repr(float(line.value))
    elif line.kind == "parameter":
        attrs["value-column"] = f"[{PARAMETERS}].{bracket(line.parameter)}"
    elif line.kind == "quartiles":
        attrs["tile-count"] = 4
    if line.label:
        attrs.update({"label": f"{line.label} <Value>", "label-type": "custom"})
    else:
        attrs["label-type"] = "automatic"
    _sub(pane, "reference-line", attrs)


def _parameter_literal(param: Parameter, value: Any) -> str:
    if param.type == "number":
        number = float(value)
        return str(int(number)) if number.is_integer() else repr(number)
    return '"' + str(value).replace('"', '""') + '"'


def _parameter_column(parent: etree._Element, param: Parameter) -> None:
    """A parameter as Tableau stores it in its Parameters data source."""
    number = param.type == "number"
    has_range = number and (param.min is not None or param.max is not None)
    value = _parameter_literal(param, param.value)
    domain = "list" if not number else "range" if has_range else "any"
    column = _sub(parent, "column", {
        "caption": param.name, "datatype": "real" if number else "string",
        "name": bracket(param.name), "param-domain-type": domain, "role": "measure",
        "type": "quantitative" if number else "nominal", "value": value,
    })  # fmt: skip
    _sub(column, "calculation", {"class": "tableau", "formula": value})
    if has_range:
        bounds = {k: repr(float(v)) for k, v in (("min", param.min), ("max", param.max))
                  if v is not None}  # fmt: skip
        if param.step:
            bounds["granularity"] = repr(float(param.step))
        _sub(column, "range", bounds)
    elif not number:
        members = _sub(column, "members")
        for item in param.values or []:
            _sub(members, "member", {"value": _parameter_literal(param, item)})


def _parameters_of(spec: Spec, chart: Chart, used_cols: list[dict[str, Any]]) -> list[Parameter]:
    """The parameters a sheet reads: in its calculated fields' formulas and its lines."""
    names: list[str] = []
    for col in used_cols:
        if col.get("formula"):
            names += [p.name for p in spec.parameters
                      if f"[{PARAMETERS}].{bracket(p.name)}" in col["formula"]]  # fmt: skip
    names += [line.parameter for line in chart.lines if line.kind == "parameter"]
    return [p for name in dict.fromkeys(names) if (p := spec.parameter(name)) is not None]


def _parameters_datasource(datasources: etree._Element, spec: Spec) -> None:
    source = _sub(datasources, "datasource", {"hasconnection": "false", "inline": "true",
                                              "name": PARAMETERS,
                                              "version": WORKBOOK_VERSION})  # fmt: skip
    _sub(source, "aliases", {"enabled": "yes"})
    for param in spec.parameters:
        _parameter_column(source, param)


# ---- Dashboard -------------------------------------------------------------------------------


def page_size(height: int) -> dict[str, int | str]:
    """A page's <size>: the window's size, kept between the page's own height and a full
    screen, and between a narrow window and a wide one."""
    return {"maxheight": max(height, SCREEN_PX[1]), "maxwidth": SCREEN_PX[0],
            "minheight": height, "minwidth": MIN_WIDTH_PX, "sizing-mode": "range"}  # fmt: skip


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
        self.top = 0  # where the charts start, under the filter and parameter cards
        self.zone_ids: dict[str, list[int]] = {}  # chart id -> its sheet zones (phone layout)
        self.cards: list[etree._Element] = []  # each chart's zone, with its legend or trend

    def _attrs(self, box: Box) -> dict[str, Any]:
        col, row, w, h = box
        self.next_id += 1
        # The charts fill the part of the dashboard under the cards: top..ZONE_SCALE.
        span = ZONE_SCALE - self.top
        return {
            "h": round(h * span / self.rows),
            "id": self.next_id - 1,
            "w": round(w * ZONE_SCALE / self.columns),
            "x": round(col * ZONE_SCALE / self.columns),
            "y": self.top + round(row * span / self.rows),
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
            self.cards.append(_sub(area, "zone", {
                **self._attrs((p.col, p.row, p.w, p.h)), "floating": "true",
                "name": self.names[chart_id], "show-title": "true",
            }))  # fmt: skip

    def _sheet(self, parent: etree._Element, box: Box, extra: dict[str, Any], chart_id: str):
        """A chart's zone; with its color legend at the right (LEGEND_PX wide) if it has one."""
        name = self.names[chart_id]
        legend = self.legends.get(chart_id)
        spark = self.sparks.get(chart_id)
        if spark is not None:
            # A number card with its trend: the number on top, the line under it in a thin
            # strip (TREND_PX), as the screen draws it; the number keeps the card's width and
            # the rest of its height, so it fits.
            pair = _sub(parent, "zone", {**self._attrs(box), **extra, "param": "vert",
                                         "type-v2": "layout-flow"})  # fmt: skip
            self.cards.append(pair)
            outer = self._attrs(box)
            line_h = min(outer["h"] // 2, round(outer["h"] * TREND_PX / (box[3] * self.row_px)))
            _sub(pair, "zone", {**outer, "name": name, "show-title": "true",
                                "h": outer["h"] - line_h})  # fmt: skip
            trend = self._attrs(box)
            _sub(pair, "zone", {**trend, "fixed-size": TREND_PX, "h": line_h, "is-fixed": "true",
                                "name": spark, "show-title": "false",
                                "y": outer["y"] + outer["h"] - line_h})  # fmt: skip
            self.zone_ids[chart_id] = [outer["id"], trend["id"]]
            return
        if legend is None:
            attrs = self._attrs(box)
            zone = _sub(parent, "zone", {**attrs, **extra, "name": name, "show-title": "true"})
            self.cards.append(zone)
            self.zone_ids[chart_id] = [attrs["id"]]
            return
        pair = _sub(parent, "zone", {**self._attrs(box), **extra, "param": "horz",
                                     "type-v2": "layout-flow"})  # fmt: skip
        self.cards.append(pair)
        outer = self._attrs(box)
        self.zone_ids[chart_id] = [outer["id"]]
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


def _controls(spec: Spec, names: dict[str, str]) -> list[dict[str, Any]]:
    """The page's filter and parameter cards (docs/spec.md 5.8): each dashboard filter of a
    file a chart here uses (on one of its sheets; filter-group links the rest), then every
    parameter."""
    cards: list[dict[str, Any]] = []
    for f in spec.filters:
        chart = next((c for c in spec.charts if c.source == f.source), None)
        if chart is None:
            continue
        ds = datasource_name(spec.dataset_id, f.source)
        kind = "nominal" if f.op in ("in", "not_in") else "quantitative"
        column = Instance(f.field, "None", "none", kind).name
        card = {"name": names[chart.id], "param": f"[{ds}].{column}", "type-v2": "filter"}
        if f.control in CONTROL_MODE:
            card["mode"] = CONTROL_MODE[f.control]
        cards.append(card)
    for param in spec.parameters:
        ranged = param.type == "number" and param.min is not None and param.max is not None
        mode = "compact" if param.type == "text" else "slider" if ranged else "type_in"
        cards.append({"mode": mode, "param": f"[{PARAMETERS}].{bracket(param.name)}",
                      "type-v2": "paramctrl"})  # fmt: skip
    return cards


def _phone_layout(dash: etree._Element, spec: Spec, tiler: _Tiler, control_ids: list[int],
                  title: str) -> None:  # fmt: skip
    """Tableau's phone layout: the cards, then every chart one under another in reading order,
    scrolling (the preview's Phone view)."""
    parts: list[tuple[int, int, str | None]] = [(i, 56, None) for i in control_ids]
    ordered = sorted(spec.charts, key=lambda c: (c.position.row, c.position.col)
                     if c.position else (0, 0))  # fmt: skip
    for chart in ordered:
        ids = tiler.zone_ids.get(chart.id, [])
        height = PHONE_PX.get(chart.type, PHONE_CHART_PX)
        for n, zone_id in enumerate(ids):
            parts.append((zone_id, height, chart.id if n == 0 else f"{chart.id}:trend"))
    if not parts:
        return
    total = sum(h for _, h, _ in parts)
    layouts = _sub(dash, "devicelayouts")
    phone = _sub(layouts, "devicelayout", {"name": "Phone"})
    _sub(phone, "size", {"maxheight": total, "minheight": total, "sizing-mode": "vscroll"})
    zones = _sub(phone, "zones")
    next_id = tiler.next_id + len(control_ids) + 10
    root = _sub(zones, "zone", {"h": ZONE_SCALE, "id": next_id, "type-v2": "layout-basic",
                                "w": ZONE_SCALE, "x": 0, "y": 0})  # fmt: skip
    flow = _sub(root, "zone", {"h": ZONE_SCALE, "id": next_id + 1, "param": "vert",
                               "type-v2": "layout-flow", "w": ZONE_SCALE, "x": 0,
                               "y": 0})  # fmt: skip
    top = 0
    by_zone = {z.get("id"): z for z in dash.find("zones").iter("zone")}
    for zone_id, height, _ in parts:
        source = by_zone.get(str(zone_id))
        attrs = {k: v for k, v in (source.attrib if source is not None else {}).items()
                 if k in ("name", "param", "type-v2", "mode", "show-title")}  # fmt: skip
        h = round(height * ZONE_SCALE / total)
        _sub(flow, "zone", {**attrs, "fixed-size": height, "h": h, "id": zone_id,
                            "is-fixed": "true", "w": ZONE_SCALE, "x": 0, "y": top})  # fmt: skip
        top += h


def _zone_style(zone: etree._Element, formats: dict[str, Any]) -> None:
    """A zone's look; the schema puts it after the zone's own zones."""
    style = _sub(zone, "zone-style")
    for attr, value in formats.items():
        _sub(style, "format", {"attr": attr, "value": value})


def _dashboard(parent: etree._Element, spec: Spec, names: dict[str, str],
               legends: dict[str, str | None], title: str,
               sparks: dict[str, str] | None = None, subtitle: str = "") -> str:  # fmt: skip
    """One page: a dashboard that fills the window, laid out like the grid (see _Tiler), under
    a title bar and its filter and parameter cards, each chart on a card, and a phone layout."""
    dash = _sub(parent, "dashboard", {"name": title})
    page_bg, card_bg = page_and_card(spec.theme)
    # The title bar: the dashboard's name, then its data files in grey.
    text = _sub(_sub(_sub(dash, "layout-options"), "title"), "formatted-text")
    _sub(text, "run", {"bold": "true", "fontcolor": INK[spec.theme.background],
                       "fontname": FONT, "fontsize": "18"}, text=spec.title)  # fmt: skip
    if subtitle:
        _sub(text, "run", {"fontcolor": MUTED[spec.theme.background], "fontname": FONT,
                           "fontsize": "10"}, text=f"   {subtitle}")  # fmt: skip
    style = _sub(dash, "style")
    rule = _sub(style, "style-rule", {"element": "table"})
    _sub(rule, "format", {"attr": "background-color", "value": page_bg})
    cards = _controls(spec, names)
    tiler = _Tiler(spec, names, legends, sparks)
    # The page fills the window ("Range"): at least as tall as the preview draws it, growing
    # with the window up to a full screen, so a short page (a row of KPI cards) leaves no empty
    # grey space below it, found end to end. Rows of equal size share the extra height; a
    # smaller band (a KPI row above charts) keeps its height and the charts take the rest.
    height = tiler.rows * row_px(spec) + TITLE_BAR_PX + (CONTROLS_PX if cards else 0)
    _sub(dash, "size", page_size(height))
    if spec.parameters:
        _sub(_sub(dash, "datasources"), "datasource", {"name": PARAMETERS})
        deps = _sub(dash, "datasource-dependencies", {"datasource": PARAMETERS})
        for param in spec.parameters:
            _parameter_column(deps, param)
    zones = _sub(dash, "zones")
    root = _sub(zones, "zone", {"h": ZONE_SCALE, "id": 1, "type-v2": "layout-basic",
                                "w": ZONE_SCALE, "x": 0, "y": 0})  # fmt: skip
    control_ids: list[int] = []
    # The title bar, the filter and parameter cards, then the charts (zone ids after the
    # tiler's, so they stay unique).
    stack = _sub(root, "zone", {"h": ZONE_SCALE, "id": 9000, "param": "vert",
                                "type-v2": "layout-flow", "w": ZONE_SCALE, "x": 0,
                                "y": 0})  # fmt: skip
    title_h = round(TITLE_BAR_PX * ZONE_SCALE / height)
    bar = _sub(stack, "zone", {"fixed-size": TITLE_BAR_PX, "h": title_h, "id": 8998,
                               "is-fixed": "true", "type-v2": "title", "w": ZONE_SCALE, "x": 0,
                               "y": 0})  # fmt: skip
    _zone_style(bar, {"padding": 14})
    top = title_h
    if cards:
        strip_h = round(CONTROLS_PX * ZONE_SCALE / height)
        strip = _sub(stack, "zone", {"fixed-size": CONTROLS_PX, "h": strip_h, "id": 9001,
                                     "is-fixed": "true", "param": "horz",
                                     "type-v2": "layout-flow", "w": ZONE_SCALE, "x": 0,
                                     "y": top})  # fmt: skip
        width = ZONE_SCALE // len(cards)
        for n, card in enumerate(cards):
            control_ids.append(9002 + n)
            _sub(strip, "zone", {**card, "h": strip_h, "id": 9002 + n, "w": width,
                                 "x": n * width, "y": top})  # fmt: skip
        top += strip_h
    area = _sub(stack, "zone", {"h": ZONE_SCALE - top, "id": 8999, "type-v2": "layout-basic",
                                "w": ZONE_SCALE, "x": 0, "y": top})  # fmt: skip
    tiler.top = top
    tiler.place(area, (0, 0, spec.grid.columns, tiler.rows), list(tiler.charts))
    for zone in tiler.cards:
        # A card on the page, set apart from its neighbours: rounded, outlined if the theme
        # says so.
        border = spec.theme.border
        outline = ({"border-color": border.lower(), "border-style": "solid", "border-width": 1}
                   if border else {"border-style": "none", "border-width": 0})  # fmt: skip
        _zone_style(zone, {"background-color": card_bg, **outline,
                           "corner-radius": spec.theme.radius, "margin": CARD_MARGIN_PX,
                           "padding": CARD_PADDING_PX})  # fmt: skip
    _phone_layout(dash, spec, tiler, control_ids, title)
    _sub(dash, "simple-id", {"uuid": stable_uuid(spec.dataset_id, "dashboard", title)})
    return title


def _story(parent: etree._Element, spec: Spec, title: str, captured: dict[str, str]) -> bool:
    """Tableau's story (docs/spec.md 5.8): a story point per page, each with its caption."""
    assert spec.story is not None
    points = [(p, captured[p.page]) for p in spec.story.points if p.page in captured]
    if not points:
        return False
    dash = _sub(parent, "dashboard", {"name": title, "type": "storyboard"})
    run = _sub(_sub(_sub(dash, "layout-options"), "title"), "formatted-text")
    _sub(run, "run", text=spec.story.title)
    _sub(dash, "size", {"sizing-mode": "automatic"})
    zones = _sub(dash, "zones")
    root = _sub(zones, "zone", {"h": ZONE_SCALE, "id": 2, "type-v2": "layout-basic",
                                "w": ZONE_SCALE, "x": 0, "y": 0})  # fmt: skip
    flow = _sub(root, "zone", {"h": ZONE_SCALE, "id": 1, "param": "vert", "removable": "false",
                               "type-v2": "layout-flow", "w": ZONE_SCALE, "x": 0,
                               "y": 0})  # fmt: skip
    _sub(flow, "zone", {"h": 4453, "id": 3, "type-v2": "title", "w": ZONE_SCALE, "x": 0, "y": 0})
    _sub(flow, "zone", {"fixed-size": 125, "h": 16869, "id": 4, "is-fixed": "true",
                        "paired-zone-id": 5, "removable": "false", "type-v2": "flipboard-nav",
                        "w": ZONE_SCALE, "x": 0, "y": 4453})  # fmt: skip
    board = _sub(flow, "zone", {"h": 78678, "id": 5, "paired-zone-id": 4, "removable": "false",
                                "type-v2": "flipboard", "w": ZONE_SCALE, "x": 0,
                                "y": 21322})  # fmt: skip
    flip = _sub(board, "flipboard", {"active-id": 1, "nav-type": "caption",
                                     "show-nav-arrows": "true"})  # fmt: skip
    story_points = _sub(flip, "story-points")
    for n, (point, sheet) in enumerate(points, start=1):
        _sub(story_points, "story-point", {"caption": point.caption, "captured-sheet": sheet,
                                           "id": n})  # fmt: skip
    _sub(dash, "simple-id", {"uuid": stable_uuid(spec.dataset_id, "story", title)})
    return True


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
    numbers: dict[str, float] | None = None,
) -> tuple[bytes, dict[str, str], str]:
    """The workbook XML, the sheet name per chart id, and the dashboard's name.

    ``sources`` lists the dashboard's data files; a one-file dashboard can pass ``profile``,
    ``caption`` and ``hyper_path`` instead. ``numbers``: each number card's value, which sets
    how it's shortened (see short_format)."""
    if sources is None:
        assert profile is not None
        sources = [Source(FIRST_SOURCE, profile, caption, hyper_path)]
    # Calculated fields and field settings (docs/spec.md section 5.5) become columns' formulas,
    # captions, formats and roles.
    shown = fields.effective(spec, {s.key: s.profile for s in sources})
    sources = [Source(s.key, shown[s.key], s.caption, s.hyper_path) for s in sources]
    sources = [_with_chart_columns(spec, s) for s in sources]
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
    if spec.parameters:
        _parameters_datasource(datasources, spec)
    ds_names = {s.key: _datasource(datasources, spec, s) for s in sources}

    names: dict[str, str] = {}
    for chart in spec.charts:
        names[chart.id] = sheet_name(chart.title, set(names.values()))
    worksheets = _sub(root, "worksheets")
    numbers = numbers or {}
    legends = {
        chart.id: _worksheet(
            worksheets, spec, chart, names[chart.id], ds_names[chart.source],
            by_key[chart.source].caption, by_key[chart.source].cols,
            number_format=short_format(numbers.get(chart.id),
                                       by_key[chart.source].cols.get(chart.y.field)),
            number_px=number_size(spec, chart, number_text(
                numbers.get(chart.id), by_key[chart.source].cols.get(chart.y.field))),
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
    subtitle = " · ".join(s.caption for s in sources if s.caption)
    captured: dict[str, str] = {}  # page id -> its first dashboard (a story point shows it)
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
            titles.append(_dashboard(dashboards, part, names, legends, title, sparks, subtitle))
            captured.setdefault(page.id, title)
    dashboard = titles[0]
    story_title = None
    if spec.story is not None:
        wanted = sheet_name(spec.story.title, taken | set(titles))
        if _story(dashboards, spec, wanted, captured):
            story_title = wanted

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
    if story_title is not None:
        window = _sub(windows, "window", {"class": "dashboard", "name": story_title})
        _sub(window, "viewpoints")
        _sub(window, "active", {"id": -1})
        _sub(window, "simple-id", {"uuid": stable_uuid(spec.dataset_id, "window", story_title)})
    for sheet in [*names.values(), *sparks.values()]:
        w = _sub(windows, "window", {"class": "worksheet", "hidden": "true", "name": sheet})
        strip = _sub(_sub(_sub(w, "cards"), "edge", {"name": "left"}), "strip", {"size": 160})
        for card in ("pages", "filters", "marks"):
            _sub(strip, "card", {"type": card})
        _sub(w, "simple-id", {"uuid": stable_uuid(spec.dataset_id, "window", sheet)})

    _colors_on_datasources(root)
    xml = etree.tostring(root, xml_declaration=True, encoding="utf-8", pretty_print=True)
    return xml, names, dashboard
