"""Key findings (docs/spec.md section 5.4): what stands out in each chart, read from the
chart's own numbers.

Only the numbers decide: the biggest share, the peak, the change from the first to the last
period, the highest cell. Nothing reads what a column or value is called. The AI summary
(``ai.summary_step``) may only repeat numbers that are in these findings.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from typing import Any

from app.tableau_builder.spec import Chart, Spec

MAX_FINDINGS = 6
BLANK = "(blank)"
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def short(value: float) -> str:
    """A number the way the charts show it: 5,412 -> "5.41k", 0.256 -> "0.26"."""
    size = abs(value)
    for limit, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "k")):
        if size >= limit:
            return f"{value / limit:.3g}{suffix}"
    if size >= 100 or value == int(value):
        return f"{value:,.0f}"
    return f"{value:.3g}"


def percent(value: float) -> str:
    return f"{value:.0f}%" if abs(value) >= 10 else f"{value:.1f}%".replace(".0%", "%")


def shows_percent(chart: Chart, spec: Spec | None = None) -> bool:
    """Whether the chart's values are fractions it draws as percentages: a share of the total, a
    percent difference, or a measure the person formatted as a percent (docs/spec.md 5.5, 5.8)."""
    if chart.calc in ("pct_total", "pct_diff"):
        return True
    if spec is None or chart.y is None:
        return False
    return any(
        f.source == chart.source and f.field == chart.y.field and f.format == "percent"
        for f in spec.fields
    )


def value_text(value: float, pct: bool = False) -> str:
    """A chart value the way the chart shows it: 0.0312 -> "3.1%" on a percent chart."""
    return percent(100 * value) if pct else short(value)


def label(value: Any, chart: Chart) -> str:
    """An x value for a sentence; dates at the chart's level (month -> "Jul 2024")."""
    if value is None or value == "":
        return BLANK
    part = chart.x.date_part if chart.x else None
    if part and isinstance(value, str):
        try:
            day = dt.date.fromisoformat(value[:10])
        except ValueError:
            return value
        if part == "year":
            return str(day.year)
        if part == "quarter":
            return f"Q{(day.month - 1) // 3 + 1} {day.year}"
        if part == "month":
            return day.strftime("%b %Y")
        if part == "week":
            return f"the week of {day.isoformat()}"
        return day.isoformat()
    return str(value)


def _numbers(rows: list[dict[str, Any]]) -> list[float]:
    return [
        float(r["y"]) for r in rows
        if isinstance(r.get("y"), (int, float)) and math.isfinite(float(r["y"]))
    ]  # fmt: skip


def _leader(chart: Chart, rows: list[dict[str, Any]], pct: bool) -> list[str]:
    usable = [r for r in rows if isinstance(r.get("y"), (int, float))]
    if len(usable) < 2:
        return []
    top = max(usable, key=lambda r: r["y"])
    ys = _numbers(usable)
    total = sum(ys)
    out = []
    if chart.calc == "pct_total" and top["y"] > 0:
        # The values are already shares of the total.
        share = value_text(top["y"], True)
        out.append(f"{label(top['x'], chart)} leads {chart.title} with {share} of the total.")
    elif min(ys) >= 0 and total > 0 and top["y"] > 0:
        share = percent(100 * top["y"] / total)
        out.append(f"{label(top['x'], chart)} leads {chart.title} with {share} of the total "
                   f"({value_text(top['y'], pct)}).")  # fmt: skip
    else:
        out.append(f"{label(top['x'], chart)} is highest in {chart.title} at "
                   f"{value_text(top['y'], pct)}.")  # fmt: skip
    low = min(usable, key=lambda r: r["y"])
    if len(usable) >= 3 and low["y"] < top["y"]:
        out.append(f"The lowest in {chart.title} is {label(low['x'], chart)} at "
                   f"{value_text(low['y'], pct)}.")  # fmt: skip
    return out


def _trend(chart: Chart, rows: list[dict[str, Any]], pct: bool) -> list[str]:
    usable = [
        r for r in rows if r.get("x") not in (None, "") and isinstance(r.get("y"), (int, float))
    ]  # fmt: skip
    if len(usable) < 2:
        return []
    peak = max(usable, key=lambda r: r["y"])
    out = [f"{chart.title} peaked in {label(peak['x'], chart)} at {value_text(peak['y'], pct)}."]
    first, last = usable[0], usable[-1]
    if first["y"] != 0:
        change = 100 * (last["y"] - first["y"]) / abs(first["y"])
        way = "up" if change > 0 else "down"
        if abs(change) >= 0.05:
            span = f"{value_text(first['y'], pct)} to {value_text(last['y'], pct)}"
            out.append(f"From {label(first['x'], chart)} to {label(last['x'], chart)}, "
                       f"{chart.title} went {way} {percent(abs(change))} ({span}).")  # fmt: skip
    return out


def _cell(chart: Chart, rows: list[dict[str, Any]], pct: bool) -> list[str]:
    usable = [r for r in rows if isinstance(r.get("y"), (int, float))]
    if len(usable) < 2:
        return []
    top = max(usable, key=lambda r: r["y"])
    color = top.get("color")
    where = label(top["x"], chart) + (f" / {BLANK if color in (None, '') else color}"
                                      if "color" in top else "")  # fmt: skip
    return [f"The biggest value in {chart.title} is {where} at {value_text(top['y'], pct)}."]


def chart_findings(chart: Chart, rows: list[dict[str, Any]], spec: Spec | None = None) -> list[str]:
    """What stands out in one chart, its values written as the chart shows them."""
    pct = shows_percent(chart, spec)
    if not rows or chart.type in ("kpi", "table", "scatter", "map"):
        return []
    if len(set(_numbers(rows))) <= 1:  # every value the same: nothing stands out
        return []
    has_color = any("color" in r for r in rows)
    if chart.type in ("heatmap", "bar_stacked") or has_color:
        return _cell(chart, rows, pct)
    if chart.type in ("line", "area"):
        return _trend(chart, rows, pct)
    return _leader(chart, rows, pct)


def findings(spec: Spec, data: dict[str, Any]) -> list[dict[str, str]]:
    """Up to ``MAX_FINDINGS`` sentences, at most two per chart, in the dashboard's order."""
    out: list[dict[str, str]] = []
    for chart in spec.charts:
        rows = (data.get(chart.id) or {}).get("rows") or []
        for text in chart_findings(chart, rows, spec)[:2]:
            out.append({"chart_id": chart.id, "text": text})
    return out[:MAX_FINDINGS]


def numbers_in(text: str) -> set[str]:
    """The numbers written in a text, without thousands commas: "5,412 and 3.2k" -> {5412, 3.2}."""
    return {n.replace(",", "") for n in _NUMBER.findall(text)}
