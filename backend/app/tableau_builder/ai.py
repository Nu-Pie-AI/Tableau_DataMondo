"""The AI steps (docs/spec.md section 7): the first dashboard and chat edits.

The model decides which charts tell the data's story and what a person's message asks for.
It answers only with charts and edit operations, never Tableau XML and never numbers. Code
checks every answer against the dataset profile with ``ops.apply`` (fields exist, aggregations
fit, charts fit the grid); problems go back to the model for repair. Only the profile (names,
types, roles, ranges, common values) goes to the model, never the uploaded rows.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from datamondo_agent_kit import Tool

from app.core.ai_step import AiStep
from app.tableau_builder import findings, formula, ops
from app.tableau_builder.findings import numbers_in
from app.tableau_builder.spec import (
    AGGS,
    CHART_TYPES,
    DATE_PARTS,
    MAX_TITLE,
    Chart,
    Spec,
    as_profiles,
    empty_spec,
)

MIN_CHARTS = 3
MAX_CHARTS = 6
MAX_REPLY = 300
MAX_ANSWER = 700  # a reply that answers a question about the data
ANSWER_ROWS = 30  # values per chart the model sees to answer questions
MAX_EDIT_OPS = ops.MAX_OPS  # a whole new layout from one description fits
RECENT_CHAT = 6  # earlier messages the model reads, so "retry" or "and by month" make sense
RECENT_TEXT = 400  # characters kept of each earlier message
TEXT_VALUE = 60  # longest common value sent to the model

# ---- What the model sees -------------------------------------------------------------------


def profile_for_ai(profile: dict[str, Any]) -> dict[str, Any]:
    """The profile without counts the model doesn't need; long values cut short."""
    columns = []
    for c in profile["columns"]:
        item: dict[str, Any] = {"name": c["name"], "type": c["type"], "role": c["role"],
                                "distinct": c["distinct"], "nulls": c["nulls"]}  # fmt: skip
        if c.get("min") is not None:
            item["min"], item["max"] = c["min"], c["max"]
        if c.get("top_values"):
            item["common_values"] = [str(v["value"])[:TEXT_VALUE] for v in c["top_values"][:10]]
        if c.get("geo"):
            item["place"] = c["geo"]
        if c.get("code"):
            item["code"] = True
        if c.get("label"):
            item["shown_as"] = c["label"]
        if c.get("formula"):
            item["calculated"] = c["formula"]
        columns.append(item)
    return {"row_count": profile["row_count"], "columns": columns}


# ---- Tool schemas ----------------------------------------------------------------------------

_POSITION = {
    "type": "object",
    "description": "Optional place on a 12-column grid (rows are 80 px). Left out: placed "
    "automatically in the first free spot.",
    "properties": {
        "col": {"type": "integer", "minimum": 0, "maximum": 11},
        "row": {"type": "integer", "minimum": 0},
        "w": {"type": "integer", "minimum": 1, "maximum": 12},
        "h": {"type": "integer", "minimum": 1, "maximum": 8},
    },
    "required": ["col", "row", "w", "h"],
}
_FILTER = {
    "type": "object",
    "properties": {
        "source": {
            "type": "string",
            "description": 'The data file (data source) it uses, like "s2". Left out: "s1".',
        },
        "field": {"type": "string"},
        "op": {"type": "string", "enum": ["in", "not_in", "between", "last_n", "top", "bottom"]},
        "values": {"type": "array", "items": {"type": ["string", "number", "boolean"]}},
        "min": {"type": ["number", "string"]},
        "max": {"type": ["number", "string"]},
        "n": {"type": "integer", "minimum": 1},
        "unit": {"type": "string", "enum": ["day", "week", "month", "quarter", "year"]},
        "by": {"type": "string", "description": "top / bottom: the column to rank by."},
        "agg": {
            "type": "string",
            "enum": list(AGGS),
            "description": "top / bottom: how by is added up (sum unless said).",
        },
    },
    "required": ["field", "op"],
}
_LINE = {
    "type": "object",
    "properties": {
        "kind": {
            "type": "string",
            "enum": ["average", "median", "min", "max", "constant", "parameter", "quartiles"],
        },  # fmt: skip
        "value": {"type": ["number", "null"], "description": "For constant: where it sits."},
        "parameter": {"type": ["string", "null"], "description": "For parameter: its name."},
        "label": {"type": ["string", "null"]},
    },
    "required": ["kind"],
}
_PARAMETER = {
    "type": "object",
    "description": "A value people set on the dashboard (a slider or a list). Formulas read "
    "it as [Parameters].[Name]; a reference line can sit at it.",
    "properties": {
        "name": {"type": "string", "description": "No square brackets."},
        "type": {"type": "string", "enum": ["number", "text"]},
        "value": {"type": ["number", "string"]},
        "min": {"type": ["number", "null"]},
        "max": {"type": ["number", "null"]},
        "step": {"type": ["number", "null"]},
        "values": {
            "type": ["array", "null"],
            "items": {"type": "string"},
            "description": "For text: the choices.",
        },  # fmt: skip
    },
    "required": ["name", "type", "value"],
}
_CHART = {
    "type": "object",
    "properties": {
        "source": {
            "type": "string",
            "description": 'The data file (data source) it uses, like "s2". Left out: "s1".',
        },
        "page": {
            "type": ["string", "null"],
            "description": 'The page it goes on, like "p2". Left out: the first page.',
        },
        "title": {"type": "string", "description": f"At most {MAX_TITLE} characters."},
        "type": {"type": "string", "enum": list(CHART_TYPES)},
        "x": {
            "type": ["object", "null"],
            "description": "The category or date axis. For kpi: null, or a date field with "
            "date_part for the card's trend line and change since the period before.",
            "properties": {
                "field": {"type": "string"},
                "date_part": {"type": ["string", "null"], "enum": [*DATE_PARTS, None]},
            },
            "required": ["field"],
        },
        "y": {
            "type": "object",
            "properties": {
                "field": {"type": "string"},
                "agg": {"type": "string", "enum": list(AGGS)},
            },
            "required": ["field", "agg"],
        },
        "color": {
            "type": "object",
            "properties": {
                "field": {"type": ["string", "null"]},
                "value": {"type": ["string", "null"], "pattern": "^#[0-9a-fA-F]{6}$"},
            },
        },
        "sort": {
            "type": ["object", "null"],
            "properties": {
                "by": {"type": "string", "enum": ["x", "y"]},
                "dir": {"type": "string", "enum": ["asc", "desc"]},
            },
            "required": ["by", "dir"],
        },
        "filters": {"type": "array", "items": _FILTER},
        "position": _POSITION,
        "lines": {"type": "array", "maxItems": 3, "items": _LINE},
        "calc": {"type": "string", "enum": ["pct_total", "rank", "running_total", "pct_diff"]},
        "y2": {
            "type": "object",
            "properties": {
                "field": {"type": "string"},
                "agg": {"type": "string", "enum": list(AGGS)},
            },
            "required": ["field", "agg"],
        },  # fmt: skip
        "tooltip": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
    },
    "required": ["title", "type", "y"],
}

CHART_RULES = """Chart rules:
- kpi: y is one number (sum, avg, count, countd, min, max). x is null, or a date field with a
  date_part to show a small trend line and the change since the period before.
- bar, bar_horizontal, line, area, pie: x is a dimension (a category or a date with date_part);
  y is aggregated. line and area suit dates.
- bar_stacked: like bar, plus color.field (a second category).
- scatter: x and y are number fields; y.agg is "none" (one mark per row).
- table: x is the row category; y aggregated; color.field optionally a second row category.
- heatmap: x is a category (columns), color.field a second category (rows), y aggregated.
- map: x is a column marked as a place (country or state); y aggregated.
- donut: like pie, with a hole showing the total.
- treemap, bubble (packed bubbles): x is a category, y aggregated; each category's rectangle
  or circle is sized by y. No color.field (each category has its own color).
- histogram: x is a number field (it's split into equal bins); y is the same field with agg
  "count" (how many rows fall in each bin). No color.field.
- A text, date or boolean field on y only takes count or countd.
- color.field must have at most 20 distinct values; color.value is one of the theme's palette
  colors (Tableau 10 unless the dashboard's theme says otherwise).
- Use only column names exactly as listed."""

CREATE_TOOL = Tool(
    name="submit_dashboard",
    description="Submit the first dashboard for the dataset.",
    input_schema={
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": f"At most {MAX_TITLE} characters."},
            "charts": {
                "type": "array",
                "items": _CHART,
                "minItems": MIN_CHARTS,
                "maxItems": MAX_CHARTS,
            },  # fmt: skip
            "codes": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Number columns whose values name something rather than count "
                "or measure it (ids, keys, codes, phone or zip numbers). Adding them up or "
                "averaging them means nothing; they become categories. Empty when there are none.",
            },
            "amounts": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Whole-number columns that count or measure something (amounts, "
                "quantities, scores), so adding them up means something. Every integer column "
                "goes in exactly one of codes or amounts.",
            },
            "filters": {
                "type": "array",
                "items": _FILTER,
                "maxItems": 4,
                "description": "Dashboard filters, only when the person's request asks for them.",
            },
            "percents": {
                "type": "array",
                "items": {"type": "string"},
                "maxItems": 8,
                "description": "Number columns holding a share, rate or progress as a fraction "
                "(0.63 meaning 63%), shown as percentages. Only columns whose values all lie "
                "between 0 and 1. Empty when there are none.",
            },
        },
        "required": ["title", "charts", "codes", "amounts"],
    },
)

MAX_FIRST_KPIS = 4  # one row of number cards on a new dashboard

EDIT_TOOL = Tool(
    name="submit_edit",
    description="Submit the changes to the dashboard and a one-sentence reply to the person.",
    input_schema={
        "type": "object",
        "properties": {
            "reply": {
                "type": "string",
                "description": f"For a change: one sentence, at most {MAX_REPLY} characters, "
                "saying what changed. For a question about the data: the answer from "
                f"chart_values, at most {MAX_ANSWER} characters. When the request is unclear: "
                "a question back.",
            },
            "ops": {
                "type": "array",
                "maxItems": MAX_EDIT_OPS,
                "description": "Edit operations, applied in order. Empty when asking a question.",
                "items": {
                    "type": "object",
                    "properties": {
                        "op": {
                            "type": "string",
                            "enum": [
                                "add_chart",
                                "remove_chart",
                                "set_chart_type",
                                "set_field",
                                "set_color",
                                "set_sort",
                                "add_filter",
                                "remove_filter",
                                "set_title",
                                "move_chart",
                                "resize_chart",
                                "set_source",
                                "add_page",
                                "rename_page",
                                "remove_page",
                                "set_page",
                                "set_chart_options",
                                "set_filter_control",
                                "add_parameter",
                                "set_parameter",
                                "remove_parameter",
                                "set_story",
                                "add_calc",
                                "remove_calc",
                            ],
                        },  # fmt: skip
                        "chart_id": {"type": ["string", "null"]},
                        "chart": _CHART,
                        "type": {"type": "string", "enum": list(CHART_TYPES)},
                        "axis": {"type": "string", "enum": ["x", "y"]},
                        "field": {"type": ["string", "null"]},
                        "agg": {"type": "string", "enum": list(AGGS)},
                        "date_part": {"type": ["string", "null"], "enum": [*DATE_PARTS, None]},
                        "value": {"type": ["string", "null"]},
                        "sort": {"type": ["object", "null"]},
                        "scope": {"type": "string"},
                        "filter": _FILTER,
                        "filter_id": {"type": "string"},
                        "title": {"type": "string"},
                        "position": _POSITION,
                        "source": {"type": "string"},
                        "page_id": {"type": "string"},
                        "name": {"type": "string"},
                        "formula": {
                            "type": "string",
                            "description": "add_calc: a row-level Tableau formula, fields in "
                            "brackets: [Profit] / [Sales].",
                        },
                        "lines": {"type": "array", "maxItems": 3, "items": _LINE},
                        "calc": {
                            "type": "string",
                            "enum": ["pct_total", "rank", "running_total", "pct_diff", "none"],
                        },  # fmt: skip
                        "y2": {"type": ["object", "null"]},
                        "tooltip": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
                        "control": {
                            "type": "string",
                            "enum": ["list", "dropdown", "multi", "radio", "slider"],
                        },
                        "parameter": _PARAMETER,
                        "story": {"type": ["object", "null"]},
                    },
                    "required": ["op"],
                },
            },
        },
        "required": ["reply", "ops"],
    },
)

EDIT_OPS_GUIDE = """Operations (each an object with "op"):
- add_chart {chart}; remove_chart {chart_id}; set_chart_type {chart_id, type}
- set_field {chart_id, axis: "x"|"y", field, agg?, date_part?}
- set_color {chart_id, field} or {chart_id, value}; set {field: null, value: null} to clear
- set_sort {chart_id, sort: {by: "x"|"y", dir: "asc"|"desc"} or null}
- add_filter {scope: "dashboard" or a chart id, filter}; remove_filter {scope, filter_id}
- Filters: in / not_in {values}; between {min?, max?}; last_n {n, unit} on a date; top /
  bottom {n, by, agg}: only the n values of field with the largest (smallest) agg of by. "Top
  10 products by sales" is a top filter on the chart (scope its id), sorted by y descending;
  a chart only sorted still shows every value, so never call a sorted chart "top N".
- set_title {chart_id, title}; chart_id null renames the dashboard
- move_chart / resize_chart {chart_id, position: {col, row, w, h}}
- set_source {chart_id, source}: the chart uses another data file (its fields must be there)
- add_page {name}; rename_page {page_id, name}; remove_page {page_id} (its charts move to the
  first page); set_page {chart_id, page_id}. Pages are the workbook's dashboard tabs ("pages"
  in the dashboard, "page" on a chart: none means the first page). A new page's id is the
  next free "p<n>"; add_chart with "page" puts a chart on it. Each page has its own grid.
- set_chart_options {chart_id, lines?, calc?, y2?, tooltip?}: only the keys given change.
  lines: up to 3 reference lines on the value axis (average, median, min, max, quartiles, a
  constant value, or at a number parameter). calc: a table calculation along the category:
  pct_total (share of total), rank, running_total, pct_diff (change from the mark before),
  "none" to take it off; not on kpi or scatter. y2: {field, agg} a second measure on its own
  axis (bar, line, area), null to take it off. tooltip: measures added to the tooltip.
- set_filter_control {filter_id, control}: how a dashboard filter shows: list, dropdown,
  multi (multi-select dropdown), radio, or slider (range filters only).
- add_parameter {parameter}; set_parameter {name, value}; remove_parameter {name} (refused
  while a calculated field or a line uses it).
- set_story {story: {title, points: [{page, caption}]}} or {story: null}: the workbook's
  story, one point per page with its caption.
- add_calc {source?, name, formula}: a calculated field (a new name, or an existing calculated
  field's to change it); remove_calc {source?, name}. The formula works row by row in
  Tableau's syntax, fields in brackets: [Profit] / [Sales]; no SUM or AVG (the chart picks
  the aggregation) except in {FIXED [Field] : SUM([Sales])}. Later operations in the same
  answer can chart the new field by its name ("profit ratio by category": add_calc, then
  add_chart with y {field: name, agg: avg}).

When the dashboard has several data files ("sources"), each chart and each dashboard filter
uses one of them, named by its key ("s1", "s2", ...). A new chart or filter names its source;
its fields must be columns of that file. A dashboard filter only filters charts of its source."""


# ---- Checked answers -------------------------------------------------------------------------


def _clean_chart(raw: Any) -> Any:
    """Models often send explicit nulls or extra keys; keep the chart's own keys only."""
    if not isinstance(raw, dict):
        return raw
    chart = {k: v for k, v in raw.items() if k in _CHART["properties"] and v is not None}
    if isinstance(chart.get("color"), dict):
        chart["color"] = {k: v for k, v in chart["color"].items() if k in ("field", "value")}
    return chart


def _clean_op(raw: Any) -> Any:
    if not isinstance(raw, dict):
        return raw
    op = raw.get("op")
    allowed = {f for model in ops.OP_MODELS.get(op, ()) for f in model.model_fields}
    # A calculated field's values come from the data (service.calc_columns), never the model.
    keep = {k: v for k, v in raw.items() if k in allowed and k != "column"}
    # null is meaningful for these (clear, or the dashboard's title); others drop when null
    nullable = {"field", "value", "sort", "chart_id", "date_part"}
    if op in ("set_chart_options", "set_story"):
        nullable |= {"y2", "story"}  # null takes the second axis or the story off
    keep = {k: v for k, v in keep.items() if v is not None or k in nullable}
    if "chart" in keep:
        keep["chart"] = _clean_chart(keep["chart"])
    if op == "set_color":
        keep.setdefault("field", None)
        keep.setdefault("value", None)
    return keep


@dataclass(frozen=True, slots=True)
class FirstDashboard:
    spec: Spec
    profile: dict[str, Any]  # with the columns the model marked as codes


def with_codes(profile: dict[str, Any], codes: list[str]) -> dict[str, Any]:
    """The profile with these number columns marked as codes: categories, never amounts."""
    marked = set(codes)
    columns = [
        {**c, "role": "dimension", "code": True} if c["name"] in marked else c
        for c in profile["columns"]
    ]
    return {**profile, "columns": columns}


def with_kinds(profile: dict[str, Any], codes: list[str], amounts: list[str]) -> dict[str, Any]:
    """The profile with every judged whole-number column marked: codes as categories, amounts
    as ``"amount": true`` so the file isn't asked about again."""
    marked = with_codes(profile, codes)
    kept = set(amounts)
    columns = [{**c, "amount": True} if c["name"] in kept else c for c in marked["columns"]]
    return {**marked, "columns": columns}


def unjudged(profile: dict[str, Any]) -> list[str]:
    """Whole-number columns nobody has said are ids or amounts yet."""
    return [
        c["name"]
        for c in profile["columns"]
        if c["type"] == "integer" and not c.get("code") and not c.get("amount")
        and not c.get("formula")
    ]  # fmt: skip


def code_problems(profile: dict[str, Any], codes: Any) -> list[str]:
    if not isinstance(codes, list) or not all(isinstance(c, str) for c in codes):
        return ["codes must be a list of column names"]
    types = {c["name"]: c["type"] for c in profile["columns"]}
    problems = [f"codes: there is no column {c!r}" for c in codes if c not in types]
    problems += [
        f"codes: {c!r} is {types[c]}, not a number column; leave it out"
        for c in codes
        if c in types and types[c] not in ops.NUMERIC
    ]
    return problems


def judged_problems(profile: dict[str, Any], codes: list[str], amounts: Any) -> list[str]:
    """Every whole-number column judged: an id or code, or an amount. Left out, the dashboard
    could add up ids (a total of customer numbers)."""
    if not isinstance(amounts, list) or not all(isinstance(c, str) for c in amounts):
        return ["amounts must be a list of column names"]
    both = sorted(set(codes) & set(amounts))
    problems = [f"{c!r} is in both codes and amounts; pick one" for c in both]
    left = [c for c in unjudged(profile) if c not in codes and c not in amounts]
    if left:
        names = ", ".join(repr(n) for n in left[:12])
        problems.append(
            f"say for each whole-number column whether its values name things (codes) or count "
            f"or measure something (amounts); not yet judged: {names}"
        )
    return problems


def kpi_problems(charts: list[Any]) -> list[str]:
    """A new dashboard's number cards: one row of at most 4, none repeated."""
    kpis = [c for c in charts if isinstance(c, dict) and c.get("type") == "kpi"]
    problems = []
    if len(kpis) > MAX_FIRST_KPIS:
        problems.append(f"at most {MAX_FIRST_KPIS} kpi cards; keep the ones that matter most")
    seen: set[Any] = set()
    titles: set[str] = set()
    for chart in kpis:
        y = chart.get("y") if isinstance(chart.get("y"), dict) else {}
        key = (y.get("field"), y.get("agg"), chart.get("source", "s1"))
        title = str(chart.get("title", "")).strip().lower()
        if key in seen or (title and title in titles):
            problems.append(f"kpi {chart.get('title')!r} repeats another card; drop one")
        seen.add(key)
        titles.add(title)
    return problems


def percent_problems(profile: dict[str, Any], percents: Any) -> list[str]:
    """The AI says which columns are fractions; the data must agree: numbers from 0 to 1."""
    if not isinstance(percents, list) or not all(isinstance(c, str) for c in percents):
        return ["percents must be a list of column names"]
    cols = {c["name"]: c for c in profile["columns"]}
    problems = [f"percents: there is no column {c!r}" for c in percents if c not in cols]
    for name in percents:
        col = cols.get(name)
        if col is None:
            continue
        if col["type"] not in ops.NUMERIC:
            problems.append(f"percents: {name!r} is {col['type']}, not a number column")
            continue
        low, high = col.get("min"), col.get("max")
        if not all(isinstance(v, int | float) for v in (low, high)) or low < 0 or high > 1:
            problems.append(
                f"percents: {name!r} runs from {low} to {high}, not between 0 and 1; leave it out"
            )
    return problems


def create_step(
    profile: dict[str, Any], dataset_id: str, ask: str | None = None
) -> AiStep[FirstDashboard]:
    """``ask``: what the person described on the start page, if anything."""

    def check(arguments: dict[str, Any], text: str) -> tuple[FirstDashboard | None, list[str]]:
        title = arguments.get("title")
        charts = arguments.get("charts")
        codes = arguments.get("codes") or []
        percents = arguments.get("percents") or []
        problems: list[str] = code_problems(profile, codes) + percent_problems(profile, percents)
        if not problems:
            problems += judged_problems(profile, codes, arguments.get("amounts", []))
        if isinstance(charts, list):
            problems += kpi_problems(charts)
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= MAX_TITLE:
            problems.append(f"title must have 1 to {MAX_TITLE} characters")
        if not isinstance(charts, list) or not MIN_CHARTS <= len(charts) <= MAX_CHARTS:
            problems.append(f"charts must be a list of {MIN_CHARTS} to {MAX_CHARTS} charts")
        if problems:
            return None, problems
        raw = [{"op": "add_chart", "chart": _clean_chart(c)} for c in charts]
        raw += [{"op": "set_field_options", "field": c, "format": "percent"} for c in percents]
        filters = arguments.get("filters") or []
        if not isinstance(filters, list) or len(filters) > 4:
            return None, ["filters must be a list of at most 4 filters"]
        raw += [{"op": "add_filter", "scope": "dashboard", "filter": f} for f in filters]
        parsed, problems = ops.parse_ops(raw)
        if problems:
            return None, [p.replace("ops.", "charts.", 1) for p in problems]
        if not any(isinstance(c, dict) and c.get("position") for c in charts):
            # No layout asked for: the number cards in one short row, charts two by two, so
            # the first Tableau page shows charts too.
            parsed.append(ops.SetLayout(op="set_layout", layout="kpi_grid"))
        amounts = [a for a in arguments.get("amounts", []) if isinstance(a, str)]
        marked = with_kinds(profile, codes, amounts)
        spec, problems = ops.apply(empty_spec(dataset_id, title.strip()), parsed, marked)
        if spec is None:
            return None, problems
        return FirstDashboard(spec=spec, profile=marked), problems

    return AiStep(
        name="dashboard_create",
        tool=CREATE_TOOL,
        instructions=(
            "You design a first dashboard for a dataset a person just uploaded. You see the "
            "dataset's profile (columns, types, roles, ranges, common values), never its "
            f"rows. Choose {MIN_CHARTS} to {MAX_CHARTS} charts that show what matters in this "
            "data: usually one or more kpi cards for the main measures, a trend over the main "
            "date if there is one, and breakdowns by the most useful categories. Give the "
            "dashboard and each chart a short, plain title. Leave positions out unless you "
            "want a specific layout. Use at most 4 kpi cards, each for a different measure. "
            "Judge every whole-number column: list in codes those whose values name things "
            "(ids, keys, codes) rather than amounts, and use them only as categories or with "
            "count or countd; list the rest in amounts. List in percents the number columns "
            "holding a share, rate or progress as a fraction from 0 to 1, so they show as "
            "percentages."
            + (
                " The person described the dashboard they want in request: build that. Each "
                "chart and filter it names comes first, with the fields it names (or the "
                "closest columns); fill the rest with what matters in the data. Title the "
                "dashboard after the request. Add filters only when it asks for them."
                if ask
                else ""
            )
            + "\n\n"
            + CHART_RULES
        ),
        check=check,
    )


@dataclass(frozen=True, slots=True)
class EditAnswer:
    reply: str
    spec: Spec | None  # None when the answer changes nothing (a question)


def chart_values(spec: Spec, data: dict[str, Any]) -> dict[str, Any]:
    """What each chart shows, by chart id: its title, findings and values, the way the charts
    write them. The model answers questions about the data from these and nothing else."""
    out: dict[str, Any] = {}
    for chart in spec.charts:
        rows = (data.get(chart.id) or {}).get("rows") or []
        lines = findings.chart_findings(chart, rows, spec)
        pct = findings.shows_percent(chart, spec)
        for row in rows[:ANSWER_ROWS]:
            if isinstance(row.get("y"), int | float):
                lines.append(f"{point_label(chart, row)}: {findings.value_text(row['y'], pct)}")
        if len(rows) > ANSWER_ROWS:
            lines.append(f"(and {len(rows) - ANSWER_ROWS} more)")
        if lines:
            out[chart.id] = {"title": chart.title, "values": lines}
    return out


def answer_numbers(values: dict[str, Any]) -> set[str]:
    """Numbers an answer may use besides those in what the model read: a fraction as a
    percentage (0.63 -> 63), since such fields show as percentages."""
    out: set[str] = set()
    for chart in values.values():
        for line in chart["values"]:
            for n in numbers_in(line):
                v = float(n)
                if 0 < v <= 1:
                    out |= {f"{v * 100:.0f}", f"{v * 100:.1f}".removesuffix(".0")}
    return out


def edit_step(
    spec: Spec,
    profile: dict[str, Any],
    extra_numbers: set[str] | None = None,
    calc_columns: Callable[[list[Any]], None] | None = None,
) -> AiStep[EditAnswer]:
    """``profile`` is the dashboard's one profile, or its profiles by data source key.
    ``extra_numbers``: numbers an answer may use besides those in the text it reads.
    ``calc_columns`` works out the values of calculated fields the answer adds (without it,
    one can't be added: service.calc_columns)."""

    def reply_problems(reply: Any, has_ops: bool, text: str) -> list[str]:
        limit = MAX_REPLY if has_ops else MAX_ANSWER
        if not isinstance(reply, str) or not 1 <= len(reply.strip()) <= limit:
            return [f"reply must be text of at most {limit} characters"]
        if has_ops:
            return []
        invented = sorted(numbers_in(reply) - numbers_in(text) - (extra_numbers or set()))
        if invented:
            return [
                "these numbers are not in chart_values: " + ", ".join(invented)
                + ". Answer only with chart_values' numbers, written the same way; if no chart "
                "shows it, say so and offer a chart that would."
            ]  # fmt: skip
        return []

    def check(arguments: dict[str, Any], text: str) -> tuple[EditAnswer | None, list[str]]:
        reply = arguments.get("reply")
        raw_ops = arguments.get("ops", [])
        problems: list[str] = []
        if not isinstance(raw_ops, list) or len(raw_ops) > MAX_EDIT_OPS:
            problems.append(
                f"ops must be a list of at most {MAX_EDIT_OPS} operations: change existing "
                "charts with set_* operations rather than removing and adding them, and leave "
                "the rest for the person to ask next (say so in the reply)"
            )
            raw_ops = []
        problems += reply_problems(reply, bool(raw_ops), text)
        if problems:
            return None, problems
        if not raw_ops:
            return EditAnswer(reply=reply.strip(), spec=None), []
        parsed, problems = ops.parse_ops([_clean_op(o) for o in raw_ops])
        if problems:
            return None, problems
        if calc_columns is not None:
            calc_columns(parsed)
        new, problems = ops.apply(spec, parsed, profile)
        if new is None:
            return None, problems
        return EditAnswer(reply=reply.strip(), spec=new), []

    return AiStep(
        name="dashboard_edit",
        tool=EDIT_TOOL,
        instructions=(
            "You change a dashboard as a person asks. You see the dataset's profile, the "
            "current dashboard spec, the chart the person has selected (if any) and their "
            "message. Answer with edit operations and a one-sentence reply that says what "
            "you changed. When a chart is selected, the message is about that chart unless it "
            "says otherwise. When the message is unclear (which chart, which field), ask in "
            "the reply and send no operations. When the message is a question about the data "
            "(which is highest, how much, what changed), answer it in the reply from "
            "chart_values, with their numbers written the same way, and send no operations; "
            "if no chart shows the answer, say so and offer to add a chart that would. Never "
            "invent numbers. earlier_messages is the conversation so far: when the message "
            "refers to it (retry, try again, that too, undo that), act on what it refers to; "
            "a request that failed before (the agent's message after it has failed: true) is "
            "to be done now, without asking what to retry.\n\n"
            + EDIT_OPS_GUIDE
            + "\n\n"
            + CHART_RULES
        ),
        check=check,
        text_answer=lambda written, text: written_edit(written, text, check),
    )


def written_edit(
    written: str,
    text: str,
    check: Any,
) -> tuple[EditAnswer | None, list[str]]:
    """A written answer: a plain reply, or the tool's arguments written out as JSON (bare or
    in a code fence), which some models send instead of calling the tool. Shown as a reply,
    that JSON reached the person as code and the change was lost (found testing live)."""
    body = written.strip()
    if body.startswith("```"):
        body = body.split("\n", 1)[1] if "\n" in body else ""
        body = body.rsplit("```", 1)[0].strip()
    if not body.startswith(("{", "[")):
        return check({"reply": written, "ops": []}, text)
    try:
        arguments = json.loads(body)
    except ValueError:
        arguments = None
    if not isinstance(arguments, dict):
        return None, [
            f"Answer by calling {EDIT_TOOL.name} with reply and ops, not by writing them."
        ]
    return check({"reply": arguments.get("reply"), "ops": arguments.get("ops", [])}, text)


async def can_ask(platform: Any, viewer: Any) -> bool:
    """Whether any model is enabled (so a failed answer and "no AI" get different replies)."""
    from app.core.ai_step import choose_model

    return await choose_model(platform, viewer, None) is not None


def create_text(profile: dict[str, Any], file_name: str, ask: str | None = None) -> str:
    data: dict[str, Any] = {"file": file_name, "profile": profile_for_ai(profile)}
    if ask:
        data["request"] = ask
    return json.dumps(data, default=str)


def edit_text(
    spec: Spec,
    profile: dict[str, Any],
    message: str,
    chart_id: str | None,
    files: dict[str, str] | None = None,
    values: dict[str, Any] | None = None,
    recent: list[dict[str, str]] | None = None,
) -> str:
    """What the model reads for an edit. With several data files: each file's key, name and
    profile; with one, its profile as before."""
    profiles = as_profiles(profile)
    if len(profiles) > 1:
        data: dict[str, Any] = {
            "sources": [
                {"key": k, "file": (files or {}).get(k, k), "profile": profile_for_ai(p)}
                for k, p in profiles.items()
            ]
        }
    else:
        data = {"profile": profile_for_ai(next(iter(profiles.values())))}
    return json.dumps(
        {
            **data,
            "dashboard": spec.model_dump(mode="json"),
            "chart_values": values or {},
            # The conversation so far, oldest first: what "retry" or "do that too" refers to.
            "earlier_messages": recent or [],
            "selected_chart": chart_id,
            "message": message,
        },
        default=str,
    )


# ---- Summary of the key findings (docs/spec.md section 7.3) -------------------------------

MAX_SUMMARY = 500

SUMMARY_TOOL = Tool(
    name="submit_summary",
    description="Submit a short summary of the dashboard's key findings for the person.",
    input_schema={
        "type": "object",
        "properties": {
            "summary": {
                "type": "string",
                "description": f"Two or three plain sentences, at most {MAX_SUMMARY} characters.",
            },
        },
        "required": ["summary"],
    },
)


# ---- Ids in a file added later (docs/spec.md section 7) -----------------------------------

KINDS_TOOL = Tool(
    name="submit_columns",
    description="Say which whole-number columns of the file name things and which count things.",
    input_schema={
        "type": "object",
        "properties": {
            "codes": CREATE_TOOL.input_schema["properties"]["codes"],
            "amounts": CREATE_TOOL.input_schema["properties"]["amounts"],
        },
        "required": ["codes", "amounts"],
    },
)


def kinds_step(profile: dict[str, Any]) -> AiStep[dict[str, Any]]:
    """The model judges each whole-number column; code checks every one is judged, once, and
    only number columns are codes. The answer is the profile with the marks."""

    def check(arguments: dict[str, Any], text: str) -> tuple[dict[str, Any] | None, list[str]]:
        codes, amounts = arguments.get("codes"), arguments.get("amounts")
        problems = code_problems(profile, codes)
        if not problems:
            problems = judged_problems(profile, codes, amounts)
        if problems:
            return None, problems
        return with_kinds(profile, codes, amounts), []

    return AiStep(
        name="column_kinds",
        tool=KINDS_TOOL,
        instructions=(
            "You read the profile of a data file: its columns' names, types, ranges, how many "
            "different values each has and its most common values (never its rows). For each "
            "whole-number column, decide whether its values name something (ids, keys, codes, "
            "phone or zip numbers: adding them up means nothing) or count or measure something "
            "(amounts, quantities, scores). Judge every whole-number column, each once."
        ),
        check=check,
    )


def kinds_text(profile: dict[str, Any], file_name: str) -> str:
    asked = set(unjudged(profile))
    columns = [{k: c.get(k) for k in ("name", "type", "distinct", "nulls", "min", "max")}
               for c in profile["columns"] if c["name"] in asked]  # fmt: skip
    return json.dumps({"file": file_name, "row_count": profile["row_count"], "columns": columns},
                      default=str)  # fmt: skip


def summary_step(facts: list[str]) -> AiStep[str]:
    """The model writes the summary; code checks every number in it is one of the facts'."""
    allowed = numbers_in(" ".join(facts))

    def check(arguments: dict[str, Any], text: str) -> tuple[str | None, list[str]]:
        summary = arguments.get("summary")
        if not isinstance(summary, str) or not 1 <= len(summary.strip()) <= MAX_SUMMARY:
            return None, [f"summary must be text of at most {MAX_SUMMARY} characters"]
        invented = sorted(numbers_in(summary) - allowed)
        if invented:
            return None, [
                "these numbers are not in the findings: "
                + ", ".join(invented)
                + ". Use only the numbers in the findings, written the same way."
            ]
        return summary.strip(), []

    return AiStep(
        name="dashboard_summary",
        tool=SUMMARY_TOOL,
        instructions=(
            "You summarize a dashboard for a busy reader. You get its title and its key "
            "findings, each computed from the data. Write two or three plain sentences: what "
            "matters most and how the findings connect. Use only the numbers in the findings, "
            "written exactly as they are; never compute or invent new ones. No headings, no "
            "lists, no advice you can't back with a finding."
        ),
        check=check,
    )


def summary_text(title: str, facts: list[str]) -> str:
    return json.dumps({"dashboard": title, "findings": facts})


# ---- Calculated field from plain words (docs/spec.md section 7) ---------------------------

FORMULA_TOOL = Tool(
    name="submit_formula",
    description="Submit a calculated field for what the person described.",
    input_schema={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "A short name for the new field."},
            "formula": {
                "type": "string",
                "description": "The formula in Tableau's syntax, fields in brackets: "
                "[Sales] - [Cost].",
            },
        },
        "required": ["name", "formula"],
    },
)


@dataclass(frozen=True, slots=True)
class FormulaAnswer:
    name: str
    formula: str


def formula_step(
    cols: dict[str, dict[str, Any]],
    calc_names: set[str],
    params: dict[str, tuple[str, Any]] | None = None,
) -> AiStep[FormulaAnswer]:
    """``cols`` are the data file's own columns; a formula may only use them (and the
    dashboard's parameters, ``params``)."""
    data_cols = {k: v for k, v in cols.items() if not v.get("formula")}

    def check(arguments: dict[str, Any], text: str) -> tuple[FormulaAnswer | None, list[str]]:
        name = " ".join(str(arguments.get("name") or "").split())
        text_formula = str(arguments.get("formula") or "")
        problems: list[str] = []
        if not 1 <= len(name) <= 80:
            problems.append("name must be 1 to 80 characters")
        elif name in data_cols:
            problems.append(f"{name!r} is already a column; pick another name")
        try:
            compiled = formula.compile_formula(text_formula, data_cols, params)
        except formula.FormulaError as exc:
            problems.append(f"formula: {exc}")
        if problems:
            return None, problems
        return FormulaAnswer(name=name, formula=compiled.tableau), []

    allowed = ", ".join(sorted(formula.FUNCTIONS))
    return AiStep(
        name="calc_field",
        tool=FORMULA_TOOL,
        instructions=(
            "You turn a person's description of a new field into a Tableau formula. You get "
            "the data file's columns and their types. Use only these columns, written in "
            "brackets like [Sales]. The formula works row by row: no SUM, AVG or other "
            "aggregations (the chart picks those), except inside a level of detail expression "
            "like {FIXED [Customer] : SUM([Sales])}, which gives every row the total for its "
            "customer. You can use + - * /, comparisons, AND, OR, NOT, IF ... THEN ... ELSEIF "
            "... ELSE ... END, CASE [Field] WHEN 'a' THEN ... ELSE ... END, 'text', numbers, "
            f"#2025-01-31# and these functions: {allowed}. DATEDIFF's first value is 'day', "
            "'month' or 'year'. The dashboard's parameters, if any, are written "
            "[Parameters].[Name]. "
            "Give the field a short, clear name. Existing calculated fields: "
            + (", ".join(sorted(calc_names)) or "none")
            + "; using one of their names replaces it."
        ),
        check=check,
    )


def formula_text(cols: dict[str, dict[str, Any]], message: str,
                 parameters: list[Any] | None = None) -> str:  # fmt: skip
    data = profile_for_ai({"row_count": 0, "columns": [c for c in cols.values()
                                                        if not c.get("formula")]})  # fmt: skip
    params = [{"name": p.name, "type": p.type, "value": p.value} for p in parameters or []]
    return json.dumps({"columns": data["columns"], "parameters": params, "request": message},
                      default=str)  # fmt: skip


# ---- Explain a chart (docs/spec.md section 7) ---------------------------------------------

MAX_EXPLAIN = 600
MAX_UNUSUAL = 5
EXPLAIN_ROWS = 80

EXPLAIN_TOOL = Tool(
    name="submit_explanation",
    description="Explain what the chart shows and point out unusual values.",
    input_schema={
        "type": "object",
        "properties": {
            "summary": {
                "type": "string",
                "description": f"Two to four plain sentences, at most {MAX_EXPLAIN} characters.",
            },
            "unusual": {
                "type": "array",
                "maxItems": MAX_UNUSUAL,
                "description": "Points that stand out (a spike, a dip, an outlier); empty when "
                "nothing does.",
                "items": {
                    "type": "object",
                    "properties": {
                        "point": {"type": "string", "description": "The point's label, as listed."},
                        "why": {"type": "string", "description": "One short sentence."},
                    },
                    "required": ["point", "why"],
                },
            },
        },
        "required": ["summary", "unusual"],
    },
)


@dataclass(frozen=True, slots=True)
class Explanation:
    summary: str
    unusual: list[dict[str, Any]]  # {"x", "color", "why"}: x and color as in the chart's rows


def point_label(chart: Chart, row: dict[str, Any]) -> str:
    text = findings.label(row.get("x"), chart) if chart.type != "kpi" else "Total"
    if row.get("color") is not None:
        text += f" / {row['color']}"
    return text


def explain_facts(chart: Chart, rows: list[dict[str, Any]]) -> list[str]:
    """What the model may say: the chart's findings and each point's value."""
    lines = findings.chart_findings(chart, rows)
    pct = findings.shows_percent(chart)
    for row in rows[:EXPLAIN_ROWS]:
        if isinstance(row.get("y"), int | float):
            lines.append(f"{point_label(chart, row)}: {findings.value_text(row['y'], pct)}")
    return lines


def explain_step(chart: Chart, rows: list[dict[str, Any]]) -> AiStep[Explanation]:
    facts = explain_facts(chart, rows)
    allowed = numbers_in(" ".join(facts))
    points = {point_label(chart, r): r for r in rows[:EXPLAIN_ROWS]}

    def check(arguments: dict[str, Any], text: str) -> tuple[Explanation | None, list[str]]:
        summary = arguments.get("summary")
        raw = arguments.get("unusual") or []
        problems: list[str] = []
        if not isinstance(summary, str) or not 1 <= len(summary.strip()) <= MAX_EXPLAIN:
            problems.append(f"summary must be text of at most {MAX_EXPLAIN} characters")
        else:
            invented = sorted(numbers_in(summary) - allowed)
            if invented:
                problems.append(
                    "these numbers are not in the facts: "
                    + ", ".join(invented)
                    + ". Use only the facts' numbers, written the same way."
                )
        unusual: list[dict[str, Any]] = []
        if not isinstance(raw, list) or len(raw) > MAX_UNUSUAL:
            problems.append(f"unusual is a list of at most {MAX_UNUSUAL} points")
            raw = []
        for item in raw:
            label = str((item or {}).get("point", "")).strip()
            why = str((item or {}).get("why", "")).strip()
            row = points.get(label)
            if row is None:
                problems.append(f"{label!r} is not one of the listed points")
            elif not 1 <= len(why) <= 200:
                problems.append(f"why for {label!r} must be one short sentence")
            elif invented := sorted(numbers_in(why) - allowed):
                problems.append(f"why for {label!r} uses numbers not in the facts: "
                                + ", ".join(invented))  # fmt: skip
            else:
                unusual.append({"x": row.get("x"), "color": row.get("color"), "why": why})
        if problems:
            return None, problems
        return Explanation(summary=str(summary).strip(), unusual=unusual), []

    return AiStep(
        name="chart_explain",
        tool=EXPLAIN_TOOL,
        instructions=(
            "You explain one chart to a busy reader. You get its title, what it measures and "
            "facts computed from its data: each point's value and what stands out. Write two "
            "to four plain sentences on what the chart shows and what matters. Then list the "
            "points that are unusual for this data (a spike, a dip, an outlier), each with "
            "its label exactly as listed and one short reason; none when nothing stands out. "
            "Use only the numbers in the facts, written exactly as they are; never compute "
            "new ones."
        ),
        check=check,
    )


def explain_text(chart: Chart, rows: list[dict[str, Any]]) -> str:
    about = {"title": chart.title, "type": chart.type,
             "measure": f"{chart.y.agg} of {chart.y.field}",
             "by": chart.x.field if chart.x else None, "color": chart.color.field}  # fmt: skip
    return json.dumps({"chart": about, "facts": explain_facts(chart, rows)}, default=str)
