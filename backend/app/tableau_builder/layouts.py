"""Layouts (docs/spec.md section 5.6): where a dashboard's charts sit, as grid boxes.

A built-in layout arranges any number of charts; a saved template is a list of boxes, each for
a number card (``kpi``) or another chart, filled in order. Charts with no box left go below,
two to a row. The workbook places each chart in the same box (tableau/twb.py), so the layout
in Tableau is the preview's.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.tableau_builder.spec import GRID_COLUMNS, MAX_HEIGHT, Chart, Position, Strict

LAYOUTS = ("kpi_grid", "hero", "kpi_side", "report", "executive")
Layout = Literal["kpi_grid", "hero", "kpi_side", "report", "executive"]
KPI_H = 2
CHART_H = 4
HERO_H = 6


class Box(Strict):
    """One place in a saved layout: for a number card or for another chart."""

    kind: Literal["kpi", "chart"]
    col: int = Field(ge=0, lt=GRID_COLUMNS)
    row: int = Field(ge=0, le=200)
    w: int = Field(ge=1, le=GRID_COLUMNS)
    h: int = Field(ge=1, le=MAX_HEIGHT)


def _kpi_row(kpis: list[Chart], top: int) -> tuple[dict[str, Position], int]:
    """Number cards across the top, up to 4 a row."""
    out: dict[str, Position] = {}
    for start in range(0, len(kpis), 4):
        row = kpis[start : start + 4]
        w = GRID_COLUMNS // len(row)
        for i, chart in enumerate(row):
            out[chart.id] = Position(col=i * w, row=top, w=w, h=KPI_H)
        top += KPI_H
    return out, top


def _pairs(charts: list[Chart], top: int, col: int = 0, width: int = GRID_COLUMNS,
           per_row: int = 2) -> dict[str, Position]:  # fmt: skip
    out: dict[str, Position] = {}
    w = width // per_row
    for i, chart in enumerate(charts):
        out[chart.id] = Position(
            col=col + (i % per_row) * w, row=top + (i // per_row) * CHART_H, w=w, h=CHART_H
        )
    return out


def _bottom(positions: dict[str, Position]) -> int:
    return max((p.row + p.h for p in positions.values()), default=0)


def arrange(charts: list[Chart], layout: Layout) -> dict[str, Position]:
    """The position of each chart, by id, in a built-in layout."""
    kpis = [c for c in charts if c.type == "kpi"]
    others = [c for c in charts if c.type != "kpi"]
    if layout == "kpi_side" and kpis:
        out = {c.id: Position(col=0, row=i * KPI_H, w=3, h=KPI_H) for i, c in enumerate(kpis)}
        out |= _pairs(others, 0, col=3, width=GRID_COLUMNS - 3, per_row=1)
        return out
    out, top = _kpi_row(kpis, 0)
    if layout == "report":
        out |= _pairs(others, top, per_row=1)
    elif layout == "executive":
        # Number cards, then the charts three to a row: the most on one screen.
        out |= _pairs(others, top, per_row=3)
    elif layout == "hero" and others:
        hero, side, rest = others[0], others[1:3], others[3:]
        # One screen: the number cards and the hero (6 rows) fit one Tableau page.
        out[hero.id] = Position(col=0, row=top, w=8, h=HERO_H)
        for i, chart in enumerate(side):
            out[chart.id] = Position(col=8, row=top + i * HERO_H // 2, w=4, h=HERO_H // 2)
        out |= _pairs(rest, top + HERO_H)
    else:
        out |= _pairs(others, top)
    return out


def fill(charts: list[Chart], boxes: list[Box]) -> dict[str, Position]:
    """The position of each chart in a saved layout: number cards take the ``kpi`` boxes in
    order, other charts the ``chart`` boxes; any left over go below, two to a row."""
    out: dict[str, Position] = {}
    spare: list[Chart] = []
    free = {kind: [b for b in boxes if b.kind == kind] for kind in ("kpi", "chart")}
    used: list[tuple[str, Box]] = []
    for chart in charts:
        kind = "kpi" if chart.type == "kpi" else "chart"
        if free[kind]:
            b = free[kind].pop(0)
            out[chart.id] = Position(col=b.col, row=b.row, w=b.w, h=b.h)
            used.append((chart.id, b))
        else:
            spare.append(chart)
    out |= _share_rows(used, free["kpi"] + free["chart"])
    out |= _pairs(spare, _bottom(out))
    return out


def _share_rows(used: list[tuple[str, Box]], empty: list[Box]) -> dict[str, Position]:
    """Charts in a row of places that isn't full share the whole row, so no blank place is
    left (three numbers in a design for six spread across it). Only a run of places side by
    side, of one kind and height: a row with a tall place between short ones stays as it is."""
    out: dict[str, Position] = {}
    runs: dict[tuple[str, int, int], list[tuple[str | None, Box]]] = {}
    for chart_id, b in [*used, *((None, b) for b in empty)]:
        runs.setdefault((b.kind, b.row, b.h), []).append((chart_id, b))
    for run in runs.values():
        run.sort(key=lambda item: item[1].col)
        filled = [chart_id for chart_id, _ in run if chart_id is not None]
        side_by_side = all(
            a.col + a.w == b.col for (_, a), (_, b) in zip(run, run[1:], strict=False)
        )
        if not filled or len(filled) == len(run) or not side_by_side:
            continue
        start, end = run[0][1].col, run[-1][1].col + run[-1][1].w
        width, row, h = (end - start) // len(filled), run[0][1].row, run[0][1].h
        for i, chart_id in enumerate(filled):
            last = i == len(filled) - 1
            col = start + i * width
            out[chart_id] = Position(col=col, row=row, w=end - col if last else width, h=h)
    return out


def boxes_of(charts: list[Chart]) -> list[Box]:
    """A dashboard's layout as boxes, to save as a template: top to bottom, left to right."""
    placed = sorted(
        (c for c in charts if c.position), key=lambda c: (c.position.row, c.position.col)
    )
    return [
        Box(kind="kpi" if c.type == "kpi" else "chart", col=c.position.col, row=c.position.row,
            w=c.position.w, h=c.position.h)
        for c in placed
    ]  # fmt: skip
