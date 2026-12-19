"""The dashboard spec (docs/spec.md section 5.2): the one document both the preview and the
Tableau file are built from.

These models check the *shape*. Whether the fields exist and fit the chart type is checked
against the dataset profile in ``ops.py``.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ChartType = Literal[
    "bar", "bar_horizontal", "bar_stacked", "line", "area", "scatter", "pie", "kpi", "table",
    "heatmap", "map", "donut", "treemap", "bubble", "histogram",
]  # fmt: skip
# Charts that show a category's share or size by marks alone, no axes (docs/spec.md 5.3).
PARTS_TYPES = ("pie", "donut", "treemap", "bubble")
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

# The themes' palettes (docs/spec.md section 5.6): the preview (frontend/src/types.ts THEMES)
# and the workbook use the same colors in the same order; tests/test_design.py checks both.
PALETTES: dict[str, list[str]] = {
    # Tableau 10, Tableau's default
    "tableau10": [
        "#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f",
        "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac",
    ],
    # Tableau's Color Blind palette
    "colorblind": [
        "#1170aa", "#fc7d0b", "#a3acb9", "#57606c", "#5fa2ce",
        "#c85200", "#7b848f", "#a3cce9", "#ffbc79", "#c8d0d9",
    ],
    "ocean": [
        "#0b3c5d", "#1d6fa3", "#3a9fd8", "#2a9d8f", "#5e60ce",
        "#264653", "#48bfe3", "#8cc8ec", "#80c7b9", "#b5d0e6",
    ],
    "sunset": [
        "#d94801", "#7f2704", "#fd8d3c", "#e9c46a", "#bc4749",
        "#9c6644", "#f4a261", "#e76f51", "#fdbe85", "#f2cc8f",
    ],
    "greyscale": [
        "#252525", "#636363", "#969696", "#3b3b3b", "#7a7a7a",
        "#bdbdbd", "#4f4f4f", "#a6a6a6", "#d0d0d0", "#8a8a8a",
    ],
}  # fmt: skip
# A heat map's color ramp, low to high, per theme (a custom theme: light grey to its first color).
RAMPS: dict[str, tuple[str, str]] = {
    "tableau10": ("#bce4d8", "#2c5985"), "colorblind": ("#c8d0d9", "#1170aa"),
    "ocean": ("#d4ecf9", "#0b3c5d"), "sunset": ("#feedde", "#7f2704"),
    "greyscale": ("#eeeeee", "#252525"),
}  # fmt: skip
# Background and text per theme background, the same in the preview and the workbook.
BACKGROUNDS: dict[str, tuple[str, str]] = {"light": ("#ffffff", "#333333"),
                                           "dark": ("#1f2329", "#e6e6e6")}  # fmt: skip
TITLE_SIZES: dict[str, int] = {"small": 10, "normal": 11, "large": 14}
HEX = r"^#[0-9a-fA-F]{6}$"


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


# How a dashboard filter shows on the dashboard (docs/spec.md section 5.8), as Tableau's filter
# cards: a list of checkboxes, a single-value dropdown, a multi-value dropdown, radio buttons,
# or a range slider.
FilterControl = Literal["list", "dropdown", "multi", "radio", "slider"]
# A reference line on a chart's value axis (docs/spec.md section 5.8): computed over the
# chart's marks (as Tableau's per-table lines), at a fixed value, at a parameter's value, or
# the quartiles (25th, 50th and 75th percentile).
RefKind = Literal["average", "median", "min", "max", "constant", "parameter", "quartiles"]
# A table calculation on a chart's measure (Tableau's quick table calculations), computed
# along the chart's marks in their order.
TableCalc = Literal["pct_total", "rank", "running_total", "pct_diff"]
MAX_PARAMETERS = 10


class RefLine(Strict):
    kind: RefKind
    value: float | None = None  # constant
    parameter: str | None = Field(default=None, max_length=60)
    label: str | None = Field(default=None, max_length=40)


class Filter(Strict):
    id: str = Field(default="", max_length=10)
    # A dashboard filter applies to the charts of this source; a chart's filter to its chart.
    source: str = Field(default=FIRST_SOURCE, pattern=SOURCE_KEY)
    field: str = Field(min_length=1, max_length=200)
    op: Literal["in", "not_in", "between", "last_n", "top", "bottom"]
    values: list[str | int | float | bool] | None = Field(default=None, max_length=50)
    min: float | str | None = None
    max: float | str | None = None
    n: int | None = Field(default=None, ge=1, le=1000)
    unit: DateUnit | None = None
    # top / bottom: the n values of ``field`` with the largest (smallest) ``agg`` of ``by``,
    # like Tableau's Top filter: "the top 10 products by sales".
    by: str | None = Field(default=None, max_length=200)
    agg: Agg | None = None
    control: FilterControl | None = None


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
    # The workbook page it sits on (docs/spec.md section 5.7); none means the first page.
    page: str | None = Field(default=None, pattern=r"^p[0-9]{1,2}$")
    # docs/spec.md section 5.8: reference lines, a table calculation on y, a second measure on
    # its own axis (a line on the right), and extra measures in the tooltip.
    lines: list[RefLine] = Field(default_factory=list, max_length=3)
    calc: TableCalc | None = None
    y2: YEncoding | None = None
    tooltip: list[str] = Field(default_factory=list, max_length=5)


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
    # A whole-number field the person says names things (an id: counted, never added up) or
    # counts things (an amount), whatever the AI judged.
    kind: Literal["id", "amount"] | None = None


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
    """Chart colors, background and title size (docs/spec.md section 5.6). ``custom`` uses
    ``colors``, the organization's brand colors."""

    palette: Literal["tableau10", "colorblind", "ocean", "sunset", "greyscale", "custom"] = (
        "tableau10"
    )
    colors: list[Annotated[str, Field(pattern=HEX)]] = Field(default_factory=list, max_length=10)
    background: Literal["light", "dark"] = "light"
    font_size: Literal["small", "normal", "large"] = "normal"
    # The page and the cards on it (docs/spec.md 5.6); unset keeps the standard look
    # (CARD_COLORS). A border draws a thin outline round each card.
    page: Annotated[str, Field(pattern=HEX)] | None = None
    card: Annotated[str, Field(pattern=HEX)] | None = None
    radius: int = Field(default=12, ge=0, le=24)
    border: Annotated[str, Field(pattern=HEX)] | None = None

    @model_validator(mode="after")
    def _custom_has_colors(self) -> Theme:
        if self.palette == "custom" and len(self.colors) < 2:
            raise ValueError("a custom theme needs 2 to 10 colors")
        return self


# The standard page and card colors per background: the screen's (frontend/src/styles.css
# .grid, .chart-card) and the workbook's.
CARD_COLORS: dict[str, tuple[str, str]] = {"light": ("#f4f5f7", "#ffffff"),
                                           "dark": ("#16191d", "#1f2329")}  # fmt: skip


def page_and_card(theme: Theme) -> tuple[str, str]:
    """The page's color and its cards', the theme's own or the standard ones."""
    page, card = CARD_COLORS[theme.background]
    return (theme.page or page).lower(), (theme.card or card).lower()


def palette_of(theme: Theme) -> list[str]:
    return (
        [c.lower() for c in theme.colors] if theme.palette == "custom" else PALETTES[theme.palette]
    )


def ramp_of(theme: Theme) -> tuple[str, str]:
    return (
        ("#eeeeee", theme.colors[0].lower()) if theme.palette == "custom" else RAMPS[theme.palette]
    )


MAX_PAGES = 8
FIRST_PAGE = "p1"
FIRST_PAGE_NAME = "Overview"


class Parameter(Strict):
    """A value the person sets on the dashboard (docs/spec.md section 5.8), used in formulas as
    [Parameters].[Name] and by reference lines; a number in a range or a text from a list."""

    name: str = Field(min_length=1, max_length=60, pattern=r"^[^\[\]]+$")
    type: Literal["number", "text"]
    value: float | str
    min: float | None = None
    max: float | None = None
    step: float | None = Field(default=None, gt=0)
    values: list[str] | None = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def _fits(self) -> Parameter:
        if self.type == "number":
            if not isinstance(self.value, int | float) or isinstance(self.value, bool):
                raise ValueError("a number parameter's value is a number")
            if self.min is not None and self.max is not None and self.min > self.max:
                raise ValueError("min is above max")
            if (self.min is not None and self.value < self.min) or (
                self.max is not None and self.value > self.max
            ):
                raise ValueError("the value is outside min and max")
            if self.values is not None:
                raise ValueError("only a text parameter has a list of values")
        else:
            if not isinstance(self.value, str):
                raise ValueError("a text parameter's value is text")
            if not self.values or self.value not in self.values:
                raise ValueError("a text parameter has a list of values that includes its value")
            if self.min is not None or self.max is not None or self.step is not None:
                raise ValueError("only a number parameter has min, max or step")
        return self


class StoryPoint(Strict):
    page: str = Field(pattern=r"^p[0-9]{1,2}$")
    caption: str = Field(min_length=1, max_length=120)


class Story(Strict):
    """Tableau's story: one point per page, each with a caption (docs/spec.md section 5.8)."""

    title: str = Field(min_length=1, max_length=MAX_TITLE)
    points: list[StoryPoint] = Field(min_length=1, max_length=20)


class Page(Strict):
    """A workbook page: one dashboard tab in Tableau, with its own grid of charts."""

    id: str = Field(pattern=r"^p[0-9]{1,2}$")
    name: str = Field(min_length=1, max_length=40)


MAX_RELATIONSHIPS = 10


class Relationship(Strict):
    """How two files of a dashboard belong together (docs/spec.md section 4.6): ``main``'s
    fields matched to ``other``'s, pair by pair. It changes no data on its own."""

    id: str = Field(default="", max_length=10)
    main: str = Field(pattern=SOURCE_KEY)
    other: str = Field(pattern=SOURCE_KEY)
    on: list[tuple[str, str]] = Field(min_length=1, max_length=3)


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
    # Empty: one page, "Overview". Charts without a page are on the first one.
    pages: list[Page] = Field(default_factory=list, max_length=MAX_PAGES)
    relationships: list[Relationship] = Field(default_factory=list, max_length=MAX_RELATIONSHIPS)
    parameters: list[Parameter] = Field(default_factory=list, max_length=MAX_PARAMETERS)
    story: Story | None = None

    def parameter(self, name: str) -> Parameter | None:
        return next((p for p in self.parameters if p.name == name), None)

    def chart(self, chart_id: str) -> Chart | None:
        return next((c for c in self.charts if c.id == chart_id), None)

    def page_list(self) -> list[Page]:
        return self.pages or [Page(id=FIRST_PAGE, name=FIRST_PAGE_NAME)]

    def page_of(self, chart: Chart) -> str:
        return chart.page or self.page_list()[0].id

    def charts_on(self, page_id: str) -> list[Chart]:
        return [c for c in self.charts if self.page_of(c) == page_id]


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
