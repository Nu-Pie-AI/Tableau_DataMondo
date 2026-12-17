"""The rule-based dashboard (docs/spec.md section 9): used when the AI can't be asked, and as
the AI's fallback. Built from the profile alone, through the same edit operations."""

from __future__ import annotations

import datetime as dt
from typing import Any

from app.tableau_builder import ops
from app.tableau_builder.spec import Chart, Sort, Spec, XEncoding, YEncoding, empty_spec

MAX_KPIS = 3


def _span_days(col: dict[str, Any]) -> int | None:
    try:
        low = dt.date.fromisoformat(str(col["min"])[:10])
        high = dt.date.fromisoformat(str(col["max"])[:10])
    except (TypeError, ValueError):
        return None
    return (high - low).days


def _date_part(col: dict[str, Any]) -> str:
    days = _span_days(col)
    if days is None:
        return "month"
    if days > 3650:
        return "year"
    if days < 60:
        return "day"
    return "month"


def default_title(file_name: str) -> str:
    stem = file_name.rsplit(".", 1)[0].replace("_", " ").replace("-", " ")
    stem = " ".join(stem.split())[:70] or "Data"
    return f"{stem} overview"


def chartable(col: dict[str, Any], rows: int) -> bool:
    """A number column worth charting, judged from its values alone: at least 3 different
    values (a column that is always 0, or a 0/1 flag, makes an empty or flat chart) and
    filled in at least half the rows."""
    return col["distinct"] >= 3 and col["nulls"] * 2 <= rows


def build(profile: dict[str, Any], dataset_id: str, file_name: str) -> Spec:
    columns = profile["columns"]
    measures = [c for c in columns if c["role"] == "measure" and chartable(c, profile["row_count"])]
    dates = [c for c in columns if c["type"] in ("date", "datetime") and c["distinct"] > 1]
    categories = [
        c for c in columns
        if c["role"] == "dimension" and c["type"] in ("text", "boolean")
        and 2 <= c["distinct"] <= 50
    ]  # fmt: skip

    if measures:
        y_main = YEncoding(field=measures[0]["name"], agg="sum")
        y_label = measures[0]["name"]
    else:
        y_main = YEncoding(field=columns[0]["name"], agg="count")
        y_label = "Rows"

    # With a date, each number card shows its trend over it (docs/spec.md 5.7).
    trend = XEncoding(field=dates[0]["name"], date_part=_date_part(dates[0])) if dates else None
    charts: list[Chart] = []
    if measures:
        for m in measures[:MAX_KPIS]:
            charts.append(
                Chart(title=f"Total {m['name']}"[:80], type="kpi", x=trend,
                      y=YEncoding(field=m["name"], agg="sum"))
            )  # fmt: skip
    else:
        charts.append(Chart(title="Rows", type="kpi", x=trend, y=y_main))
    if dates:
        part = _date_part(dates[0])
        charts.append(
            Chart(
                title=f"{y_label} by {part} of {dates[0]['name']}"[:80],
                type="line",
                x=XEncoding(field=dates[0]["name"], date_part=part),
                y=y_main,
            )
        )
    for index, cat in enumerate(categories[:2]):
        charts.append(
            Chart(
                title=f"{y_label} by {cat['name']}"[:80],
                type="bar_horizontal" if index == 0 else "bar",
                x=XEncoding(field=cat["name"]),
                y=y_main,
                sort=Sort(by="y", dir="desc"),
            )
        )
    charts = charts[:6]

    spec = empty_spec(dataset_id, default_title(file_name))
    # KPI cards share the top row; the other charts fill 6-wide slots below.
    kpis = [c for c in charts if c.type == "kpi"]
    width = 12 // max(len(kpis), 1)
    operations: list[Any] = []
    for index, chart in enumerate(kpis):
        chart.position = ops.Position(col=index * width, row=0, w=width, h=2)
        operations.append(ops.AddChart(op="add_chart", chart=chart))
    for chart in charts:
        if chart.type != "kpi":  # placed by ops: first free 6 x 4 slot under the cards
            operations.append(ops.AddChart(op="add_chart", chart=chart))
    built, problems = ops.apply(spec, operations, profile)
    if built is None:  # pragma: no cover: rules only name columns of the profile
        raise RuntimeError("; ".join(problems))
    return built
