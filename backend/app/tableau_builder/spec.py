"""The dashboard spec (docs/spec.md section 5.2): the one document both the preview and the
Tableau file are built from.

These models check the *shape*. Whether the fields exist and fit the chart type is checked
against the dataset profile in ``ops.py``.
"""

from __future__ import annotations

from typing import Annotated, Literal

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
    field: str = Field(min_length=1, max_length=200)
    op: Literal["in", "not_in", "between", "last_n"]
    values: list[str | int | float | bool] | None = Field(default=None, max_length=50)
    min: float | str | None = None
    max: float | str | None = None
    n: int | None = Field(default=None, ge=1, le=1000)
    unit: DateUnit | None = None


class Chart(Strict):
    id: str = Field(default="", max_length=10)
    title: str = Field(min_length=1, max_length=MAX_TITLE)
    type: ChartType
    x: XEncoding | None = None
    y: YEncoding
    color: ColorEncoding = Field(default_factory=ColorEncoding)
    sort: Sort | None = None
    filters: list[Filter] = Field(default_factory=list, max_length=10)
    position: Position | None = None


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

    def chart(self, chart_id: str) -> Chart | None:
        return next((c for c in self.charts if c.id == chart_id), None)


def empty_spec(dataset_id: str, title: str = "Dashboard") -> Spec:
    return Spec(title=title, dataset_id=dataset_id)
