"""Edit operations (docs/design.md section 5, docs/spec.md section 6): the only code that
changes a dashboard spec.

Chat, click and the first build all send operations. ``apply`` applies a list all or nothing
and checks the result against the dataset profile, so a field that doesn't exist, an
aggregation that doesn't fit, or a chart outside the grid never reaches the preview or the
Tableau file. Problems are written for the model (repairs) and for the person (click edits).
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from app.tableau_builder import fields, formula, layouts
from app.tableau_builder.spec import (
    GRID_COLUMNS,
    MAX_CALCS,
    MAX_CHARTS,
    MAX_PAGES,
    MAX_PARAMETERS,
    MAX_RELATIONSHIPS,
    MAX_TITLE,
    PARTS_TYPES,
    Agg,
    CalcField,
    Chart,
    ChartType,
    ColorEncoding,
    DatePart,
    FieldFormat,
    FieldSetting,
    Filter,
    FilterControl,
    Page,
    Parameter,
    Position,
    RefLine,
    Relationship,
    Sort,
    Spec,
    Story,
    TableCalc,
    Theme,
    XEncoding,
    YEncoding,
    as_profiles,
    palette_of,
)

MAX_COLOR_VALUES = 20
MAX_ROW_VALUES = 200
MAX_OPS = 20


class Op(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AddChart(Op):
    op: Literal["add_chart"]
    chart: Chart


class RemoveChart(Op):
    op: Literal["remove_chart"]
    chart_id: str


class SetChartType(Op):
    op: Literal["set_chart_type"]
    chart_id: str
    type: ChartType


class SetField(Op):
    op: Literal["set_field"]
    chart_id: str
    axis: Literal["x", "y"]
    field: str | None = Field(max_length=200)
    agg: Agg | None = None
    date_part: DatePart | None = None


class SetColor(Op):
    op: Literal["set_color"]
    chart_id: str
    field: str | None = Field(default=None, max_length=200)
    value: str | None = Field(default=None, max_length=20)


class SetSort(Op):
    op: Literal["set_sort"]
    chart_id: str
    sort: Sort | None


class AddFilter(Op):
    op: Literal["add_filter"]
    scope: str = Field(description='"dashboard" or a chart id')
    filter: Filter


class RemoveFilter(Op):
    op: Literal["remove_filter"]
    scope: str
    filter_id: str


class SetTitle(Op):
    op: Literal["set_title"]
    chart_id: str | None = Field(default=None, description="null for the dashboard's title")
    title: str = Field(max_length=200)


class MoveChart(Op):
    op: Literal["move_chart", "resize_chart"]
    chart_id: str
    position: Position


class SetSource(Op):
    op: Literal["set_source"]
    chart_id: str
    source: str = Field(pattern=r"^s[1-8]$", description="the data source key, like s2")


class SetTheme(Op):
    """A new theme. Charts with one fixed color keep their place in the palette: the second
    color of the old palette becomes the second of the new."""

    op: Literal["set_theme"]
    theme: Theme


class SetLayout(Op):
    """Moves every chart into a layout: a built-in one, or a saved one's boxes."""

    op: Literal["set_layout"]
    layout: layouts.Layout | None = None
    boxes: list[layouts.Box] | None = Field(default=None, max_length=MAX_CHARTS)


class SetFieldOptions(Op):
    """Changes how a field shows. Leave a value out to keep it; "" or "auto" clears it."""

    op: Literal["set_field_options"]
    source: str = Field(default="s1", pattern=r"^s[1-8]$")
    field: str = Field(min_length=1, max_length=200)
    label: str | None = Field(default=None, max_length=MAX_TITLE)
    role: Literal["dimension", "measure", "auto"] | None = None
    hidden: bool | None = None
    agg: Agg | Literal["auto"] | None = None
    format: FieldFormat | Literal["auto"] | None = None
    # "id": counted, never added up (charts adding it up switch to a distinct count).
    kind: Literal["id", "amount", "auto"] | None = None


class AddCalc(Op):
    """Adds a calculated field, or changes the formula of one with that name. ``column`` is
    filled in by the server from the data; anything sent in it is replaced."""

    op: Literal["add_calc"]
    source: str = Field(default="s1", pattern=r"^s[1-8]$")
    name: str = Field(min_length=1, max_length=MAX_TITLE)
    formula: str = Field(min_length=1, max_length=formula.MAX_FORMULA)
    column: dict[str, Any] | None = None


class RemoveCalc(Op):
    op: Literal["remove_calc"]
    source: str = Field(default="s1", pattern=r"^s[1-8]$")
    name: str = Field(min_length=1, max_length=MAX_TITLE)


class AddPage(Op):
    """A new, empty workbook page after the others."""

    op: Literal["add_page"]
    name: str = Field(min_length=1, max_length=40)


class RenamePage(Op):
    op: Literal["rename_page"]
    page_id: str
    name: str = Field(min_length=1, max_length=40)


class RemovePage(Op):
    """Removes a page; its charts move to the first remaining page, below its charts."""

    op: Literal["remove_page"]
    page_id: str


class SetPage(Op):
    """Moves a chart to another page, to the first free spot there."""

    op: Literal["set_page"]
    chart_id: str
    page_id: str


class SetChartOptions(Op):
    """A chart's extras (docs/spec.md section 5.8). Leave one out to keep it; ``calc`` "none"
    clears the table calculation, ``y2`` null removes the second axis."""

    op: Literal["set_chart_options"]
    chart_id: str
    lines: list[RefLine] | None = Field(default=None, max_length=3)
    calc: TableCalc | Literal["none"] | None = None
    y2: YEncoding | None = None
    tooltip: list[str] | None = Field(default=None, max_length=5)


class SetFilterControl(Op):
    op: Literal["set_filter_control"]
    filter_id: str
    control: FilterControl


class AddParameter(Op):
    """Adds a parameter, or replaces the one with that name."""

    op: Literal["add_parameter"]
    parameter: Parameter


class SetParameter(Op):
    op: Literal["set_parameter"]
    name: str = Field(max_length=60)
    value: float | str


class RemoveParameter(Op):
    op: Literal["remove_parameter"]
    name: str = Field(max_length=60)


class SetStory(Op):
    """Tableau's story: one point per page with a caption; null removes it."""

    op: Literal["set_story"]
    story: Story | None


class AddRelationship(Op):
    """Saves how two files belong together (docs/spec.md section 4.6); the id is given here."""

    op: Literal["add_relationship"]
    relationship: Relationship


class RemoveRelationship(Op):
    op: Literal["remove_relationship"]
    id: str


AnyOp = Annotated[
    AddChart
    | RemoveChart
    | SetChartType
    | SetField
    | SetColor
    | SetSort
    | AddFilter
    | RemoveFilter
    | SetTitle
    | MoveChart
    | SetSource
    | SetTheme
    | SetLayout
    | SetFieldOptions
    | AddCalc
    | RemoveCalc
    | AddPage
    | RenamePage
    | RemovePage
    | SetPage
    | SetChartOptions
    | SetFilterControl
    | AddParameter
    | SetParameter
    | RemoveParameter
    | SetStory
    | AddRelationship
    | RemoveRelationship,
    Field(discriminator="op"),
]
OPS = TypeAdapter(list[AnyOp])
# op name -> its model, so answers from the model can be trimmed to known fields.
OP_MODELS: dict[str, tuple[type[Op], ...]] = {
    "add_chart": (AddChart,), "remove_chart": (RemoveChart,),
    "set_chart_type": (SetChartType,), "set_field": (SetField,), "set_color": (SetColor,),
    "set_sort": (SetSort,), "add_filter": (AddFilter,), "remove_filter": (RemoveFilter,),
    "set_title": (SetTitle,), "move_chart": (MoveChart,), "resize_chart": (MoveChart,),
    "set_theme": (SetTheme,), "set_layout": (SetLayout,), "set_source": (SetSource,),
    "set_field_options": (SetFieldOptions,), "add_calc": (AddCalc,), "remove_calc": (RemoveCalc,),
    "add_page": (AddPage,), "rename_page": (RenamePage,), "remove_page": (RemovePage,),
    "set_page": (SetPage,), "set_chart_options": (SetChartOptions,),
    "set_filter_control": (SetFilterControl,), "add_parameter": (AddParameter,),
    "set_parameter": (SetParameter,), "remove_parameter": (RemoveParameter,),
    "set_story": (SetStory,),
    "add_relationship": (AddRelationship,), "remove_relationship": (RemoveRelationship,),
}  # fmt: skip


def parse_ops(raw: Any) -> tuple[list[Any], list[str]]:
    """Operations from JSON (the screen's or the model's), or the problems with their shape."""
    if not isinstance(raw, list):
        return [], ["ops must be a list of operations"]
    if len(raw) > MAX_OPS:
        return [], [f"at most {MAX_OPS} operations at once"]
    try:
        return OPS.validate_python(raw), []
    except ValidationError as exc:
        return [], [_pydantic_problem(e) for e in exc.errors()[:8]]


def _pydantic_problem(error: dict[str, Any]) -> str:
    where = ".".join(str(p) for p in error.get("loc", ()))
    return f"{where}: {error.get('msg', 'invalid')}" if where else error.get("msg", "invalid")


# ---- Checks against the profile -------------------------------------------------------------

DIMENSION_TYPES = ("text", "date", "datetime", "boolean", "integer")
NUMERIC = ("integer", "number")
DATES = ("date", "datetime")


def _is_dimension(col: dict[str, Any]) -> bool:
    return col["role"] == "dimension"


def _agg_fits(col: dict[str, Any], agg: str) -> bool:
    if col["type"] in NUMERIC and not col.get("code"):
        return True
    return agg in ("count", "countd")


def check_chart(chart: Chart, cols: dict[str, dict[str, Any]], where: str) -> list[str]:
    problems: list[str] = []
    t = chart.type

    def field(name: str | None, label: str) -> dict[str, Any] | None:
        if name is None:
            return None
        col = cols.get(name)
        if col is None:
            problems.append(f"{where}: {label} field {name!r} is not a column of the data")
        return col

    x = field(chart.x.field, "x") if chart.x else None
    y = field(chart.y.field, "y")
    color = field(chart.color.field, "color")

    # x
    if t == "kpi":
        # A number card's x is its trend (docs/spec.md 5.7): a date and a date_part, or none.
        if chart.x is not None and x is not None:
            if x["type"] not in DATES:
                problems.append(f"{where}: a kpi card's x is its trend, so a date field or none")
            elif chart.x.date_part is None:
                problems.append(f"{where}: pick a date_part for the kpi card's trend")
    elif chart.x is None:
        problems.append(f"{where}: a {t} chart needs an x field")
    elif x is not None:
        if t == "scatter":
            if x["type"] not in NUMERIC:
                problems.append(f"{where}: a scatter chart needs a number field on x")
        elif t == "map":
            if not x.get("geo"):
                problems.append(f"{where}: a map needs a country or state field on x")
        elif t == "histogram":
            if x["type"] not in NUMERIC:
                problems.append(f"{where}: a histogram needs a number field on x (it bins it)")
        elif x["role"] == "measure" and x["type"] not in DATES:
            problems.append(
                f"{where}: x field {x['name']!r} is a measure; use a dimension (a category or "
                "a date) on x"
            )
        if chart.x.date_part is not None and x["type"] not in DATES:
            problems.append(f"{where}: date_part only applies to a date field")
        if x["type"] in DATES and chart.x.date_part is None and t != "scatter":
            problems.append(f"{where}: pick a date_part (year, quarter, month, week, day) for x")

    # y
    if y is not None:
        if t == "histogram":
            if chart.y.agg != "count":
                problems.append(f"{where}: a histogram counts rows: y agg 'count'")
        elif t == "scatter":
            if chart.y.agg != "none":
                problems.append(f"{where}: a scatter chart uses agg 'none' on y")
            if y["type"] not in NUMERIC:
                problems.append(f"{where}: a scatter chart needs a number field on y")
        else:
            if chart.y.agg == "none":
                problems.append(f"{where}: agg 'none' only works for scatter charts")
            elif not _agg_fits(y, chart.y.agg):
                kind = "holds codes, not amounts" if y.get("code") else f"is {y['type']}"
                problems.append(f"{where}: {y['name']!r} {kind}; use count or countd for it")

    # color
    needs_color = t in ("bar_stacked", "heatmap")
    no_color_field = t in ("kpi", "map", "histogram", *PARTS_TYPES[1:])
    if chart.color.field is not None and chart.color.value is not None:
        problems.append(f"{where}: color is either a field or a fixed value, not both")
    if needs_color and chart.color.field is None:
        problems.append(f"{where}: a {t} chart needs a color field (the second category)")
    if no_color_field and chart.color.field is not None:
        problems.append(f"{where}: a {t} chart can't be colored by a field")
    if color is not None:
        limit = MAX_ROW_VALUES if t in ("heatmap", "table") else MAX_COLOR_VALUES
        if not _is_dimension(color):
            problems.append(f"{where}: color field {color['name']!r} must be a dimension")
        elif color["type"] in DATES:
            problems.append(f"{where}: color by a date isn't supported; use a category")
        elif color["distinct"] > limit:
            problems.append(
                f"{where}: color field {color['name']!r} has {color['distinct']} values; "
                f"at most {limit}"
            )
        if chart.x is not None and color["name"] == chart.x.field:
            problems.append(f"{where}: color field is the same as x")

    for index, f in enumerate(chart.filters):
        problems += check_filter(f, cols, f"{where}.filters[{index}]")
    problems += check_extras(chart, cols, where)
    return problems


# Chart types with a value axis that reference lines, a table calculation and a second axis
# fit (docs/spec.md section 5.8).
LINE_TYPES = ("bar", "bar_horizontal", "line", "area", "scatter")
CALC_TYPES = ("bar", "bar_horizontal", "line", "area", "table", "pie")
Y2_TYPES = ("bar", "line", "area")


def check_extras(chart: Chart, cols: dict[str, dict[str, Any]], where: str,
                 parameters: list[Parameter] | None = None) -> list[str]:  # fmt: skip
    """Reference lines, the table calculation, the second axis and the tooltip of a chart."""
    problems: list[str] = []
    t = chart.type
    if chart.lines and t not in LINE_TYPES:
        problems.append(f"{where}: a {t} chart has no value axis for reference lines")
    for index, line in enumerate(chart.lines):
        at = f"{where}.lines[{index}]"
        if line.kind == "constant" and line.value is None:
            problems.append(f"{at}: a constant line needs a value")
        if line.kind != "constant" and line.value is not None:
            problems.append(f"{at}: only a constant line has a value")
        if line.kind == "parameter":
            if line.parameter is None:
                problems.append(f"{at}: name the parameter the line sits at")
            elif parameters is not None:
                param = next((p for p in parameters if p.name == line.parameter), None)
                if param is None:
                    problems.append(f"{at}: there is no parameter {line.parameter!r}")
                elif param.type != "number":
                    problems.append(f"{at}: a line sits at a number parameter")
        elif line.parameter is not None:
            problems.append(f"{at}: only a parameter line names a parameter")
    if chart.calc is not None:
        if t not in CALC_TYPES:
            problems.append(f"{where}: a {t} chart can't take a table calculation")
        elif chart.color.field is not None:
            problems.append(f"{where}: a table calculation works on a chart without a color field")
    if chart.y2 is not None:
        if t not in Y2_TYPES:
            problems.append(f"{where}: only bar, line and area charts take a second axis")
        elif chart.color.field is not None:
            problems.append(f"{where}: a second axis works on a chart without a color field")
        col = cols.get(chart.y2.field)
        if col is None:
            problems.append(f"{where}: y2 field {chart.y2.field!r} is not a column of the data")
        elif chart.y2.agg == "none":
            problems.append(f"{where}: the second axis needs an aggregation")
        elif not _agg_fits(col, chart.y2.agg):
            problems.append(f"{where}: {col['name']!r} on the second axis takes count or countd")
    for name in chart.tooltip:
        col = cols.get(name)
        if col is None:
            problems.append(f"{where}: tooltip field {name!r} is not a column of the data")
        elif col["type"] not in NUMERIC or col.get("code"):
            problems.append(f"{where}: the tooltip adds measures; {name!r} isn't one")
    if len(set(chart.tooltip)) != len(chart.tooltip):
        problems.append(f"{where}: a tooltip field is listed twice")
    return problems


def _date(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        dt.date.fromisoformat(value[:10])
        return True
    except ValueError:
        return False


def _number(value: Any) -> bool:
    """A finite number, or text that is one ("3", "2.5"); not true/false."""
    if isinstance(value, bool):
        return False
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return number == number and number not in (float("inf"), float("-inf"))


def _boolean(value: Any) -> bool:
    return isinstance(value, bool) or str(value).lower() in ("true", "false")


def check_filter(f: Filter, cols: dict[str, dict[str, Any]], where: str) -> list[str]:
    col = cols.get(f.field)
    if col is None:
        return [f"{where}: field {f.field!r} is not a column of the data"]
    problems: list[str] = []
    if f.op in ("in", "not_in"):
        if not f.values:
            problems.append(f"{where}: {f.op} needs at least one value")
        elif col["type"] in NUMERIC:
            # query.py binds these as numbers: a value that isn't one would fail there.
            wrong = [v for v in f.values if not _number(v)]
            if wrong:
                problems.append(
                    f"{where}: {f.field!r} holds numbers; "
                    f"{', '.join(repr(w) for w in wrong[:5])} is not a number"
                )
        elif col["type"] == "boolean":
            if any(not _boolean(v) for v in f.values):
                problems.append(f"{where}: {f.field!r} holds true or false values")
        elif (
            col["type"] == "text"
            and col.get("top_values") is not None
            and col["distinct"] <= len(col["top_values"])
        ):
            known = {str(v["value"]) for v in col["top_values"]}
            missing = [str(v) for v in f.values if str(v) not in known]
            if missing:
                problems.append(
                    f"{where}: {', '.join(repr(m) for m in missing[:5])} not found in {f.field!r}"
                )
    elif f.op == "between":
        if f.min is None and f.max is None:
            problems.append(f"{where}: between needs min or max")
        elif col["type"] in NUMERIC:
            if any(v is not None and not isinstance(v, int | float) for v in (f.min, f.max)):
                problems.append(f"{where}: min and max must be numbers")
        elif col["type"] in DATES:
            if any(v is not None and not _date(v) for v in (f.min, f.max)):
                problems.append(f"{where}: min and max must be dates (YYYY-MM-DD)")
        else:
            problems.append(f"{where}: between works on numbers and dates")
    elif f.op == "last_n":
        if col["type"] not in DATES:
            problems.append(f"{where}: last_n works on a date field")
        if f.n is None or f.unit is None:
            problems.append(f"{where}: last_n needs n and unit")
    elif f.op in ("top", "bottom"):
        if col["type"] in DATES or col.get("role") == "measure":
            problems.append(f"{where}: {f.op} keeps values of a category, not of {f.field!r}")
        if f.n is None:
            problems.append(f"{where}: {f.op} needs n, how many values to keep")
        by = cols.get(f.by or "")
        if by is None:
            problems.append(f"{where}: {f.op} needs by, a column of the data to rank them by")
        elif by["type"] not in NUMERIC and (f.agg or "sum") not in ("count", "countd"):
            problems.append(f"{where}: {f.by!r} isn't a number; rank by its count or countd")
    return problems


def _overlap(a: Position, b: Position) -> bool:
    return (
        a.col < b.col + b.w and b.col < a.col + a.w and a.row < b.row + b.h and b.row < a.row + a.h
    )


def check_layout(charts: list[Chart], spec: Spec | None = None) -> list[str]:
    """Every chart has a place, inside the grid, and none overlaps another on its page."""
    if spec is not None:
        return [p for page in spec.page_list() for p in check_layout(spec.charts_on(page.id))]
    problems: list[str] = []
    for chart in charts:
        p = chart.position
        if p is None:
            problems.append(f"{chart.id}: has no position")
        elif p.col + p.w > GRID_COLUMNS:
            problems.append(f"{chart.id}: col + w must be at most {GRID_COLUMNS}")
    placed = [c for c in charts if c.position is not None]
    for i, a in enumerate(placed):
        for b in placed[i + 1 :]:
            if _overlap(a.position, b.position):  # type: ignore[arg-type]
                problems.append(f"{a.id} and {b.id} overlap")
    return problems


def columns_by_source(profiles: dict[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    return {k: {c["name"]: c for c in p["columns"]} for k, p in as_profiles(profiles).items()}


def check_spec(spec: Spec, profiles: dict[str, Any]) -> list[str]:
    by_source = columns_by_source(fields.effective(spec, profiles))
    problems: list[str] = []
    if not 1 <= len(spec.charts) <= MAX_CHARTS:
        problems.append(f"a dashboard has 1 to {MAX_CHARTS} charts")
    ids = [c.id for c in spec.charts]
    if len(set(ids)) != len(ids):
        problems.append("chart ids must be unique")
    for chart in spec.charts:
        if chart.source not in by_source:
            problems.append(f"{chart.id}: there is no data source {chart.source!r}")
            continue
        problems += check_chart(chart, by_source[chart.source], chart.id)
        problems += [
            p for p in check_extras(chart, by_source[chart.source], chart.id, spec.parameters)
            if "parameter" in p
        ]  # fmt: skip
    problems += check_parameters(spec)
    palette = palette_of(spec.theme)
    for chart in spec.charts:
        if chart.color.value is not None and chart.color.value.lower() not in palette:
            problems.append(
                f"{chart.id}: color value must be one of the theme's: {', '.join(palette)}"
            )
    for index, f in enumerate(spec.filters):
        if f.source not in by_source:
            problems.append(f"filters[{index}]: there is no data source {f.source!r}")
            continue
        problems += check_filter(f, by_source[f.source], f"filters[{index}]")
    page_ids = [p.id for p in spec.pages]
    if len(set(page_ids)) != len(page_ids):
        problems.append("page ids must be unique")
    known = {p.id for p in spec.page_list()}
    for chart in spec.charts:
        if chart.page is not None and chart.page not in known:
            problems.append(f"{chart.id}: there is no page {chart.page!r}")
    problems += check_layout(spec.charts, spec)
    for index, f in enumerate(spec.filters):
        problems += check_control(f, by_source.get(f.source, {}), f"filters[{index}]")
    if spec.story is not None:
        known_pages = {p.id for p in spec.page_list()}
        for index, point in enumerate(spec.story.points):
            if point.page not in known_pages:
                problems.append(f"story.points[{index}]: there is no page {point.page!r}")
    problems += check_relationships(spec, by_source)
    return problems


def check_control(f: Filter, cols: dict[str, dict[str, Any]], where: str) -> list[str]:
    """A dashboard filter's card: a slider is for a range, the others for values."""
    if f.control is None:
        return []
    if f.control == "slider":
        return [] if f.op == "between" else [f"{where}: a slider shows a range (between) filter"]
    if f.op not in ("in", "not_in"):
        return [f"{where}: a {f.control} shows a filter on values (in or not_in)"]
    if f.control in ("dropdown", "radio") and len(f.values or []) > 1:
        return [f"{where}: a {f.control} picks one value; this filter has several"]
    return []


def check_parameters(spec: Spec) -> list[str]:
    problems: list[str] = []
    names = [p.name for p in spec.parameters]
    if len(set(names)) != len(names):
        problems.append("parameter names must be unique")
    for calc in spec.calcs:
        for name in formula.parameters_used(calc.formula):
            if spec.parameter(name) is None:
                problems.append(f"calculated field {calc.name!r} uses a missing parameter {name!r}")
    return problems


def check_relationships(spec: Spec, by_source: dict[str, dict[str, dict[str, Any]]]) -> list[str]:
    problems: list[str] = []
    seen: set[tuple[str, str, tuple[tuple[str, str], ...]]] = set()
    for r in spec.relationships:
        where = f"relationship {r.id or '(new)'}"
        if r.main == r.other:
            problems.append(f"{where}: relate two different files")
            continue
        missing = [k for k in (r.main, r.other) if k not in by_source]
        if missing:
            problems.append(f"{where}: there is no data source {missing[0]!r}")
            continue
        for left, right in r.on:
            for key, name in ((r.main, left), (r.other, right)):
                col = by_source[key].get(name)
                if col is None or col.get("formula"):
                    problems.append(f"{where}: {key} has no data field {name!r}")
        pair = (r.main, r.other, tuple(sorted(r.on)))
        mirror = (r.other, r.main, tuple(sorted((b, a) for a, b in r.on)))
        if pair in seen or mirror in seen:
            problems.append(f"{where}: these files are already related on these fields")
        seen.add(pair)
    ids = [r.id for r in spec.relationships]
    if len(set(ids)) != len(ids):
        problems.append("relationship ids must be unique")
    return problems


# ---- Applying ------------------------------------------------------------------------------


def default_size(chart_type: str) -> tuple[int, int]:
    if chart_type == "kpi":
        return 3, 2
    if chart_type in ("line", "area", "table", "heatmap", "map", "bar_stacked"):
        return 6, 4
    return 6, 4


def place(charts: list[Chart], w: int, h: int) -> Position:
    """The first free spot, top to bottom, left to right."""
    taken = [c.position for c in charts if c.position is not None]
    for row in range(0, 400):
        for col in range(0, GRID_COLUMNS - w + 1):
            spot = Position(col=col, row=row, w=w, h=h)
            if not any(_overlap(spot, t) for t in taken):
                return spot
    raise ValueError("no room")  # pragma: no cover: 12 charts always fit


def _next_id(prefix: str, existing: list[str]) -> str:
    numbers = [int(i[1:]) for i in existing if i[:1] == prefix and i[1:].isdigit()]
    return f"{prefix}{max(numbers, default=0) + 1}"


def _all_filter_ids(spec: Spec) -> list[str]:
    return [f.id for f in spec.filters] + [f.id for c in spec.charts for f in c.filters]


def _adapt_to_type(chart: Chart, cols: dict[str, dict[str, Any]]) -> None:
    """Make the obvious changes a new chart type needs, so one click is one change."""
    t = chart.type
    if t == "kpi":
        # Keep a date as the card's trend; anything else goes.
        x = cols.get(chart.x.field) if chart.x is not None else None
        if not x or x["type"] not in DATES:
            chart.x = None
        elif chart.x is not None and chart.x.date_part is None:
            chart.x.date_part = "month"
        chart.color = ColorEncoding()
        chart.sort = None
    if t == "scatter":
        chart.y.agg = "none"
        if chart.x is not None:
            chart.x.date_part = None
    elif chart.y.agg == "none":
        y = cols.get(chart.y.field)
        chart.y.agg = "sum" if y and y["type"] in NUMERIC and not y.get("code") else "count"
    if t == "map":
        chart.color = ColorEncoding(value=chart.color.value)
    if t not in ("scatter", "kpi") and chart.x is not None:
        x = cols.get(chart.x.field)
        if x and x["type"] in DATES and chart.x.date_part is None:
            chart.x.date_part = "month"


def _apply_one(
    spec: Spec, op: Any, by_source: dict[str, dict[str, dict[str, Any]]], where: str
) -> list[str]:
    def chart_of(chart_id: str) -> Chart | None:
        chart = spec.chart(chart_id)
        if chart is None:
            problems.append(f"{where}: there is no chart {chart_id!r}")
        return chart

    def cols_of(chart: Chart) -> dict[str, dict[str, Any]]:
        return by_source.get(chart.source, {})

    problems: list[str] = []
    if isinstance(op, AddChart):
        if len(spec.charts) >= MAX_CHARTS:
            return [f"{where}: a dashboard has at most {MAX_CHARTS} charts"]
        chart = op.chart.model_copy(deep=True)
        chart.id = _next_id("c", [c.id for c in spec.charts])
        for f in chart.filters:
            f.id = _next_id("f", _all_filter_ids(spec) + [g.id for g in chart.filters if g.id])
        if chart.page is not None and chart.page not in {p.id for p in spec.page_list()}:
            return [f"{where}: there is no page {chart.page!r}"]
        if chart.position is None:
            w, h = default_size(chart.type)
            chart.position = place(spec.charts_on(spec.page_of(chart)), w, h)
        spec.charts.append(chart)
    elif isinstance(op, RemoveChart):
        if chart_of(op.chart_id):
            spec.charts = [c for c in spec.charts if c.id != op.chart_id]
    elif isinstance(op, SetChartType):
        if chart := chart_of(op.chart_id):
            chart.type = op.type
            _adapt_to_type(chart, cols_of(chart))
    elif isinstance(op, SetField):
        if chart := chart_of(op.chart_id):
            col = cols_of(chart).get(op.field or "")
            if op.axis == "x":
                if op.field is None:
                    chart.x = None
                else:
                    part = op.date_part
                    if part is None and col and col["type"] in DATES and chart.type != "scatter":
                        part = "month"
                    chart.x = XEncoding(field=op.field, date_part=part)
            else:
                if op.field is None:
                    problems.append(f"{where}: every chart needs a y field")
                else:
                    agg = op.agg or chart.y.agg
                    if col and op.agg is None and agg != "none" and not _agg_fits(col, agg):
                        agg = "count"
                    chart.y = YEncoding(field=op.field, agg=agg)
    elif isinstance(op, SetColor):
        if chart := chart_of(op.chart_id):
            chart.color = ColorEncoding(
                field=op.field, value=op.value.lower() if op.value else None
            )
    elif isinstance(op, SetSort):
        if chart := chart_of(op.chart_id):
            chart.sort = op.sort
    elif isinstance(op, AddFilter):
        f = op.filter.model_copy(deep=True)
        f.id = _next_id("f", _all_filter_ids(spec))
        if op.scope == "dashboard":
            spec.filters = [g for g in spec.filters if g.field != f.field] + [f]
        elif chart := chart_of(op.scope):
            f.source = chart.source
            chart.filters = [g for g in chart.filters if g.field != f.field] + [f]
    elif isinstance(op, RemoveFilter):
        if op.scope == "dashboard":
            before = len(spec.filters)
            spec.filters = [f for f in spec.filters if f.id != op.filter_id]
            if len(spec.filters) == before:
                problems.append(f"{where}: there is no dashboard filter {op.filter_id!r}")
        elif chart := chart_of(op.scope):
            before = len(chart.filters)
            chart.filters = [f for f in chart.filters if f.id != op.filter_id]
            if len(chart.filters) == before:
                problems.append(f"{where}: chart {chart.id} has no filter {op.filter_id!r}")
    elif isinstance(op, SetTitle):
        title = " ".join(op.title.split())
        if not 1 <= len(title) <= 80:
            problems.append(f"{where}: a title has 1 to 80 characters")
        elif op.chart_id is None:
            spec.title = title
        elif chart := chart_of(op.chart_id):
            chart.title = title
    elif isinstance(op, MoveChart):
        if chart := chart_of(op.chart_id):
            chart.position = op.position
    elif isinstance(op, SetSource):
        if op.source not in by_source:
            problems.append(f"{where}: there is no data source {op.source!r}")
        elif chart := chart_of(op.chart_id):
            chart.source = op.source
            for f in chart.filters:
                f.source = op.source
    elif isinstance(op, SetTheme):
        old, new = palette_of(spec.theme), palette_of(op.theme)
        for chart in spec.charts:
            value = (chart.color.value or "").lower()
            if value in old:
                chart.color.value = new[old.index(value) % len(new)]
        spec.theme = op.theme
    elif isinstance(op, SetLayout):
        if (op.layout is None) == (op.boxes is None):
            problems.append(f"{where}: give a layout or boxes")
        else:
            # Each page gets the layout on its own.
            for page in spec.page_list():
                charts = spec.charts_on(page.id)
                placed = (
                    layouts.arrange(charts, op.layout)
                    if op.layout is not None
                    else layouts.fill(charts, op.boxes or [])
                )
                for chart in charts:
                    chart.position = placed[chart.id]
    elif isinstance(op, SetFieldOptions):
        problems += _set_field_options(spec, op, by_source, where)
    elif isinstance(op, AddCalc):
        problems += _add_calc(spec, op, by_source, where)
    elif isinstance(op, RemoveCalc):
        before = len(spec.calcs)
        spec.calcs = [c for c in spec.calcs if not (c.source == op.source and c.name == op.name)]
        if len(spec.calcs) == before:
            problems.append(f"{where}: there is no calculated field {op.name!r}")
        spec.fields = [f for f in spec.fields if not (f.source == op.source and f.field == op.name)]
    elif isinstance(op, AddPage | RenamePage | RemovePage | SetPage):
        problems += _page_op(spec, op, where)
    elif isinstance(op, SetChartOptions):
        if chart := chart_of(op.chart_id):
            given = op.model_fields_set
            if "lines" in given and op.lines is not None:
                chart.lines = [line.model_copy() for line in op.lines]
            if "calc" in given and op.calc is not None:
                chart.calc = None if op.calc == "none" else op.calc
            if "y2" in given:
                chart.y2 = op.y2
            if "tooltip" in given and op.tooltip is not None:
                chart.tooltip = list(op.tooltip)
    elif isinstance(op, SetFilterControl):
        f = next((g for g in spec.filters if g.id == op.filter_id), None)
        if f is None:
            problems.append(f"{where}: there is no dashboard filter {op.filter_id!r}")
        else:
            f.control = op.control
    elif isinstance(op, AddParameter):
        others = [p for p in spec.parameters if p.name != op.parameter.name]
        if len(others) >= MAX_PARAMETERS:
            problems.append(f"{where}: a dashboard has at most {MAX_PARAMETERS} parameters")
        else:
            spec.parameters = others + [op.parameter.model_copy()]
    elif isinstance(op, SetParameter):
        param = spec.parameter(op.name)
        if param is None:
            problems.append(f"{where}: there is no parameter {op.name!r}")
        else:
            try:
                updated = Parameter.model_validate({**param.model_dump(), "value": op.value})
            except ValidationError as exc:
                problems.append(f"{where}: {exc.errors()[0].get('msg', 'invalid value')}")
            else:
                spec.parameters = [updated if p.name == op.name else p for p in spec.parameters]
    elif isinstance(op, RemoveParameter):
        if spec.parameter(op.name) is None:
            problems.append(f"{where}: there is no parameter {op.name!r}")
        else:
            users = [c.name for c in spec.calcs if op.name in formula.parameters_used(c.formula)]
            users += [c.title for c in spec.charts
                      if any(line.parameter == op.name for line in c.lines)]  # fmt: skip
            if users:
                problems.append(f"{where}: {op.name!r} is used by {', '.join(users[:3])}; "
                                "change those first")  # fmt: skip
            else:
                spec.parameters = [p for p in spec.parameters if p.name != op.name]
    elif isinstance(op, SetStory):
        spec.story = op.story.model_copy(deep=True) if op.story else None
    elif isinstance(op, AddRelationship):
        if len(spec.relationships) >= MAX_RELATIONSHIPS:
            return [f"{where}: a dashboard keeps at most {MAX_RELATIONSHIPS} relationships"]
        rel = op.relationship.model_copy(deep=True)
        rel.id = _next_id("r", [r.id for r in spec.relationships])
        spec.relationships.append(rel)
    elif isinstance(op, RemoveRelationship):
        before = len(spec.relationships)
        spec.relationships = [r for r in spec.relationships if r.id != op.id]
        if len(spec.relationships) == before:
            problems.append(f"{where}: there is no relationship {op.id!r}")
    return problems


def _page_op(spec: Spec, op: Any, where: str) -> list[str]:
    spec.pages = spec.page_list()  # the implicit first page becomes real
    ids = [p.id for p in spec.pages]
    name = " ".join(getattr(op, "name", "").split())
    if isinstance(op, AddPage | RenamePage):
        if not name:
            return [f"{where}: a page needs a name"]
        others = [
            p.name.lower()
            for p in spec.pages
            if not (isinstance(op, RenamePage) and p.id == op.page_id)
        ]
        if name.lower() in others:
            return [f"{where}: there is already a page called {name!r}"]
    if isinstance(op, AddPage):
        if len(spec.pages) >= MAX_PAGES:
            return [f"{where}: a workbook has at most {MAX_PAGES} pages"]
        spec.pages.append(Page(id=_next_id("p", ids), name=name))
        return []
    page_id = op.page_id
    if page_id not in ids:
        return [f"{where}: there is no page {page_id!r}"]
    if isinstance(op, RenamePage):
        next(p for p in spec.pages if p.id == page_id).name = name
        return []
    if isinstance(op, RemovePage):
        if len(spec.pages) == 1:
            return [f"{where}: a workbook keeps at least one page"]
        moving = spec.charts_on(page_id)
        spec.pages = [p for p in spec.pages if p.id != page_id]
        first = spec.pages[0].id
        _move(spec, moving, first)
    else:
        chart = spec.chart(op.chart_id)
        if chart is None:
            return [f"{where}: there is no chart {op.chart_id!r}"]
        if spec.page_of(chart) != page_id:
            _move(spec, [chart], page_id)
    return []


def _move(spec: Spec, charts: list[Chart], page_id: str) -> None:
    """Puts ``charts`` on a page, each at the first free spot for its size."""
    for chart in charts:
        size = chart.position
        chart.page = page_id
        chart.position = None
        w, h = (size.w, size.h) if size else default_size(chart.type)
        chart.position = place([c for c in spec.charts_on(page_id) if c is not chart], w, h)


def _set_field_options(
    spec: Spec, op: SetFieldOptions, by_source: dict[str, dict[str, dict[str, Any]]], where: str
) -> list[str]:
    col = by_source.get(op.source, {}).get(op.field)
    if col is None:
        return [f"{where}: {op.field!r} is not a field of data source {op.source!r}"]
    numeric = col["type"] in NUMERIC
    if op.role not in (None, "auto") and not numeric:
        return [f"{where}: only number fields can switch between dimension and measure"]
    if op.format not in (None, "auto") and not numeric:
        return [f"{where}: only number fields have a number format"]
    if op.kind not in (None, "auto") and (not numeric or col.get("formula")):
        return [f"{where}: only number fields of the data can be ids or amounts"]
    if op.agg not in (None, "auto", "none") and not _agg_fits(col, op.agg):
        return [f"{where}: {op.field!r} is {col['type']}; its aggregation is count or countd"]
    if op.agg == "none":
        return [f"{where}: the default aggregation can't be none"]
    current = next((f for f in spec.fields if f.source == op.source and f.field == op.field),
                   FieldSetting(source=op.source, field=op.field))  # fmt: skip
    data = current.model_dump()
    if op.label is not None:
        label = " ".join(op.label.split())
        data["label"] = label if label and label != op.field else None
    if op.role is not None:
        data["role"] = None if op.role == "auto" else op.role
    if op.hidden is not None:
        data["hidden"] = op.hidden
    if op.agg is not None:
        data["agg"] = None if op.agg == "auto" else op.agg
    if op.format is not None:
        data["format"] = None if op.format == "auto" else op.format
    if op.kind is not None:
        data["kind"] = None if op.kind == "auto" else op.kind
        if op.kind == "id":
            # An id is never added up: its own role, aggregation and format go, and charts
            # adding it up count its different values instead.
            data.update(role=None, agg=None, format=None)
            for chart in spec.charts:
                if (chart.source == op.source and chart.y.field == op.field
                        and chart.y.agg not in ("count", "countd")):  # fmt: skip
                    chart.y = YEncoding(field=op.field, agg="countd")
    setting = FieldSetting.model_validate(data)
    others = [f for f in spec.fields if not (f.source == op.source and f.field == op.field)]
    empty = not (setting.label or setting.role or setting.hidden or setting.agg or setting.format
                 or setting.kind)  # fmt: skip
    spec.fields = others if empty else others + [setting]
    return []


def _add_calc(
    spec: Spec, op: AddCalc, by_source: dict[str, dict[str, dict[str, Any]]], where: str
) -> list[str]:
    cols = by_source.get(op.source)
    if cols is None:
        return [f"{where}: there is no data source {op.source!r}"]
    name = " ".join(op.name.split())
    existing = next((c for c in spec.calcs if c.source == op.source and c.name == name), None)
    if name in cols and existing is None:
        return [f"{where}: {name!r} is already a field of this data; pick another name"]
    if existing is None and len(spec.calcs) >= MAX_CALCS:
        return [f"{where}: a dashboard has at most {MAX_CALCS} calculated fields"]
    data_cols = {k: v for k, v in cols.items() if not v.get("formula")}
    try:
        compiled = formula.compile_formula(op.formula, data_cols, fields.parameter_values(spec))
    except formula.FormulaError as exc:
        return [f"{where}: {exc}"]
    if not op.column:
        return [f"{where}: the calculated field's values weren't worked out"]
    calc = CalcField(source=op.source, name=name, formula=compiled.tableau, column=op.column)
    others = [c for c in spec.calcs if not (c.source == op.source and c.name == name)]
    spec.calcs = others + [calc]
    return []


def apply(spec: Spec, ops: list[Any], profiles: dict[str, Any]) -> tuple[Spec | None, list[str]]:
    """The spec after ``ops`` (all or nothing), or None and the problems.

    ``profiles`` are the profiles by data source key, or one profile for a one-file dashboard.
    """
    new = spec.model_copy(deep=True)
    problems: list[str] = []
    for index, op in enumerate(ops):
        # Field settings and calculated fields change what the next operation sees.
        by_source = columns_by_source(fields.effective(new, profiles))
        problems += _apply_one(new, op, by_source, f"ops[{index}]")
    if problems:
        return None, problems
    # Round-trip through the model so field limits (title length, etc.) are checked again.
    try:
        new = Spec.model_validate(new.model_dump())
    except ValidationError as exc:
        return None, [_pydantic_problem(e) for e in exc.errors()[:8]]
    problems = check_spec(new, profiles)
    return (None, problems) if problems else (new, [])
