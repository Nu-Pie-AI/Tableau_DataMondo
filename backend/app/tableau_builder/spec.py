"""The dashboard spec (docs/spec.md section 5.2): the one document both the preview and the
Tableau file are built from.

These models check the *shape*. Whether the fields exist and fit the chart type is checked
against the dataset profile in ``ops.py``.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ChartType = Literal[
    "bar", "bar_horizontal", "bar_stacked", "line", "area", "scatter", "pie", "kpi", "table",
    "heatmap", "map",
]  # fmt: skip
Agg = Literal["sum", "avg", "count", "countd", "min", "max", "none"]
DatePart = Literal["year", "quarter", "month", "week", "day"]
DateUnit = Literal["day", "week", "month", "quarter", "year"]

CHART_TYPES: tuple[str, ...] = ChartType.__args__  # type: ignore[attr-defined]
AGGS: tuple[str, ...] = Agg.__args__  # type: ignore[attr-defined]
DATE_PARTS: tuple[str, ...] = DatePart.__args__  # type: ignore[attr-defined]

GRID_COLUMNS = 12
MAX_HEIGHT = 8
MAX_CHARTS = 12
MAX_TITLE = 80
# A dashboard can use several data files, each its own data source (docs/spec.md section 5.2).
# A source is named by a key, "s1" to "s8"; "s1" is the file the dashboard was made from, so
# specs written before there were sources still read as using it.
MAX_SOURCES = 8
FIRST_SOURCE = "s1"
SOURCE_KEY = r"^s[1-8]$"

# Tableau 10, the palette Tableau uses by default. The preview and the workbook share it.
PALETTES: dict[str, list[str]] = {
    "tableau10": [
        "#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f",
        "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac",
    ],
}  # fmt: skip


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class XEncoding(Strict):
    field: str = Field(min_length=1, max_length=200)
    date_part: DatePart | None = None


class YEncoding(Strict):
    field: str = Field(min_length=1, max_length=200)
    agg: Agg = "sum"


class ColorEncoding(Strict):
    field: str | None = Field(default=None, max_length=200)
    value: str | None = Field(default=None, max_length=20)


class Sort(Strict):
    by: Literal["x", "y"]
    dir: Literal["asc", "desc"]


class Position(Strict):
    col: int = Field(ge=0, lt=GRID_COLUMNS)
    row: int = Field(ge=0, le=200)
    w: int = Field(ge=1, le=GRID_COLUMNS)
    h: int = Field(ge=1, le=MAX_HEIGHT)


class Filter(Strict):
    id: str = Field(default="", max_length=10)
    # A dashboard filter applies to the charts of this source; a chart's filter to its chart.
    source: str = Field(default=FIRST_SOURCE, pattern=SOURCE_KEY)
    field: str = Field(min_length=1, max_length=200)
    op: Literal["in", "not_in", "between", "last_n"]
    values: list[str | int | float | bool] | None = Field(default=None, max_length=50)
    min: float | str | None = None
    max: float | str | None = None
    n: int | None = Field(default=None, ge=1, le=1000)
    unit: DateUnit | None = None


class Chart(Strict):
    id: str = Field(default="", max_length=10)
    source: str = Field(default=FIRST_SOURCE, pattern=SOURCE_KEY)
    title: str = Field(min_length=1, max_length=MAX_TITLE)
    type: ChartType
    x: XEncoding | None = None
    y: YEncoding
    color: ColorEncoding = Field(default_factory=ColorEncoding)
    sort: Sort | None = None
    filters: list[Filter] = Field(default_factory=list, max_length=10)
    position: Position | None = None


FieldFormat = Literal["integer", "decimal", "percent"]
MAX_CALCS = 30
MAX_FIELD_SETTINGS = 300


class FieldSetting(Strict):
    """How one column of a data source shows (docs/spec.md section 5.5): its name on screen and in
    Tableau, dimension or measure, hidden from the Data pane, default aggregation and format."""

    source: str = Field(default=FIRST_SOURCE, pattern=SOURCE_KEY)
    field: str = Field(min_length=1, max_length=200)
    label: str | None = Field(default=None, max_length=MAX_TITLE)
    role: Literal["dimension", "measure"] | None = None
    hidden: bool = False
    agg: Agg | None = None
    format: FieldFormat | None = None


class CalcField(Strict):
    """A calculated field: a formula over one data source's columns (``formula.py``).

    ``column`` is its profile entry, worked out from the data when it was added; the data file
    never changes, so it stays right."""

    source: str = Field(default=FIRST_SOURCE, pattern=SOURCE_KEY)
    name: str = Field(min_length=1, max_length=MAX_TITLE)
    formula: str = Field(min_length=1, max_length=1000)
    column: dict[str, Any] = Field(default_factory=dict)


class Grid(Strict):
    columns: Literal[12] = 12
    row_height: int = Field(default=80, ge=40, le=200)


class Theme(Strict):
    palette: Literal["tableau10"] = "tableau10"
    font_size: Literal["small", "normal", "large"] = "normal"


class Spec(Strict):
    spec_version: Literal[1] = 1
    title: str = Field(min_length=1, max_length=MAX_TITLE)
    dataset_id: str
    grid: Grid = Field(default_factory=Grid)
    filters: list[Filter] = Field(default_factory=list, max_length=20)
    charts: Annotated[list[Chart], Field(max_length=MAX_CHARTS)] = Field(default_factory=list)
    theme: Theme = Field(default_factory=Theme)
    fields: list[FieldSetting] = Field(default_factory=list, max_length=MAX_FIELD_SETTINGS)
    calcs: list[CalcField] = Field(default_factory=list, max_length=MAX_CALCS)

    def chart(self, chart_id: str) -> Chart | None:
        return next((c for c in self.charts if c.id == chart_id), None)


def as_profiles(profiles: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Profiles by source key. One profile on its own is the first source's."""
    return {FIRST_SOURCE: profiles} if "columns" in profiles else profiles


def next_source_key(taken: list[str]) -> str | None:
    for n in range(1, MAX_SOURCES + 1):
        if f"s{n}" not in taken:
            return f"s{n}"
    return None


def empty_spec(dataset_id: str, title: str = "Dashboard") -> Spec:
    return Spec(title=title, dataset_id=dataset_id)
