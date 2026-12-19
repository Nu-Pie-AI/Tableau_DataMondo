"""Chart data (docs/spec.md section 5.3): one DuckDB query per chart on the Parquet copy.

Every number on screen comes from here, never from the model. Field names are checked against
the profile before a query is built (``ops.check_spec``) and are always quoted; filter values
are bound as parameters, never written into the SQL.

The same meanings are used in the Tableau file: SUM, AVG, COUNT (non-null), COUNTD, MIN, MAX;
dates truncated to the year, quarter, month, week (starting Monday) or day; null groups kept.
"""

from __future__ import annotations

import datetime as dt
import math
from pathlib import Path
from typing import Any

import duckdb
from dateutil.relativedelta import relativedelta

from app.tableau_builder import fields
from app.tableau_builder.ingest import quote
from app.tableau_builder.profile import plain
from app.tableau_builder.spec import FIRST_SOURCE, PARTS_TYPES, Chart, Filter, Spec, as_profiles

MAX_ROWS = 5000
MAX_TREND = 24

AGG_SQL = {
    "sum": "sum({})",
    "avg": "avg({})",
    "count": "count({})",
    "countd": "count(DISTINCT {})",
    "min": "min({})",
    "max": "max({})",
}

_UNITS = {
    "day": lambda n: relativedelta(days=n),
    "week": lambda n: relativedelta(weeks=n),
    "month": lambda n: relativedelta(months=n),
    "quarter": lambda n: relativedelta(months=3 * n),
    "year": lambda n: relativedelta(years=n),
}


def _to_date(value: Any) -> dt.date | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return dt.date.fromisoformat(str(value)[:10])


def last_n_range(f: Filter, col: dict[str, Any]) -> tuple[dt.date, dt.date] | None:
    """``last_n`` as a fixed date range ending at the latest date in the data (inclusive).
    The Tableau file gets the same range, so both show the same rows."""
    end = _to_date(col.get("max"))
    if end is None or f.n is None or f.unit is None:
        return None
    start = end - _UNITS[f.unit](f.n) + dt.timedelta(days=1)
    return start, end


def filter_sql(
    f: Filter, cols: dict[str, dict[str, Any]], params: list[Any], source: str = ""
) -> str | None:
    """``source``: the rows a top / bottom filter ranks (all of them, before other filters,
    as Tableau ranks them unless a filter is in context)."""
    col = cols[f.field]
    q = quote(f.field)
    if f.op in ("top", "bottom") and f.by and f.n and source:
        rank = AGG_SQL[f.agg or "sum"].format(quote(f.by))
        way = "DESC" if f.op == "top" else "ASC"
        keep = (
            f"SELECT CAST({q} AS VARCHAR) FROM {source} GROUP BY 1 "
            f"ORDER BY {rank} {way} NULLS LAST, 1 LIMIT {int(f.n)}"
        )
        return f"CAST({q} AS VARCHAR) IN ({keep})"
    if f.op in ("in", "not_in"):
        values = list(f.values or [])
        if col["type"] in ("integer", "number"):
            values = [float(v) for v in values]
            target = q
        elif col["type"] == "boolean":
            values = [str(v).lower() == "true" for v in values]
            target = q
        else:
            values = [str(v) for v in values]
            target = f"CAST({q} AS VARCHAR)"
        params.append(values)
        test = f"list_contains(?, {target})"
        # Tableau keeps nulls out of an "in" list and in a "not in" list's result.
        return test if f.op == "in" else f"({q} IS NULL OR NOT {test})"
    if f.op == "between":
        parts = []
        cast = "CAST({} AS DATE)" if col["type"] in ("date", "datetime") else "{}"
        for value, sign in ((f.min, ">="), (f.max, "<=")):
            if value is None:
                continue
            params.append(_to_date(value) if col["type"] in ("date", "datetime") else value)
            parts.append(f"{cast.format(q)} {sign} ?")
        return " AND ".join(parts) or None
    if f.op == "last_n":
        span = last_n_range(f, col)
        if span is None:
            return None
        params.extend(span)
        return f"CAST({q} AS DATE) BETWEEN ? AND ?"
    return None  # pragma: no cover


HISTOGRAM_BINS = 10  # about how many bars a histogram has


def bin_size(col: dict[str, Any]) -> float:
    """A histogram's bin width: a round number (1, 2, 2.5 or 5 times a power of ten) giving
    about HISTOGRAM_BINS bins over the column's range. The workbook bins by the same width."""
    low, high = col.get("min"), col.get("max")
    try:
        span = float(high) - float(low)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 1.0
    if not span > 0:
        return 1.0
    raw = span / HISTOGRAM_BINS
    power = 10.0 ** math.floor(math.log10(raw))
    step = next(m * power for m in (1, 2, 2.5, 5, 10) if m * power >= raw)
    if col.get("type") == "integer":
        step = max(1.0, round(step))
    return float(f"{step:.6g}")


def x_sql(chart: Chart, cols: dict[str, dict[str, Any]]) -> str:
    assert chart.x is not None
    q = quote(chart.x.field)
    if chart.type == "histogram":
        size = bin_size(cols[chart.x.field])
        return f"floor({q} / {size!r}) * {size!r}"
    if chart.x.date_part and cols[chart.x.field]["type"] in ("date", "datetime"):
        return f"CAST(date_trunc('{chart.x.date_part}', {q}) AS DATE)"
    return q


def tooltip_agg(col: dict[str, Any]) -> str:
    """A tooltip measure's aggregation: the field's default, or sum (as Tableau adds it)."""
    agg = col.get("default_agg") or "sum"
    return agg if agg in AGG_SQL else "sum"


def chart_sql(spec: Spec, chart: Chart, profile: dict[str, Any], source: str) -> tuple[str, list]:
    """The query for one chart: columns ``x``, ``y`` and ``color`` where used, ``y2`` for a
    second axis and ``t0``... for the tooltip's measures (docs/spec.md section 5.8)."""
    cols = {c["name"]: c for c in profile["columns"]}
    params: list[Any] = []
    # Dashboard filters apply to the charts of their data source, as in Tableau.
    applies = [f for f in spec.filters if f.source == chart.source] + chart.filters
    where = [s for f in applies if (s := filter_sql(f, cols, params, source))]
    where_sql = f" WHERE {' AND '.join(where)}" if where else ""
    yq = quote(chart.y.field)
    color = (
        chart.color.field if chart.type not in ("kpi", "map", "histogram", *PARTS_TYPES) else None
    )

    if chart.type == "kpi":
        return f"SELECT {AGG_SQL[chart.y.agg].format(yq)} AS y FROM {source}{where_sql}", params

    tips = [(f"t{i}", name) for i, name in enumerate(chart.tooltip) if name in cols]
    if chart.type == "scatter":
        select = [f"{quote(chart.x.field)} AS x", f"{yq} AS y"]  # type: ignore[union-attr]
        if color:
            select.append(f"{quote(color)} AS color")
        select += [f"{quote(name)} AS {alias}" for alias, name in tips]
        return f"SELECT {', '.join(select)} FROM {source}{where_sql}", params

    select = [f"{x_sql(chart, cols)} AS x", f"{AGG_SQL[chart.y.agg].format(yq)} AS y"]
    group = ["1"]
    if color:
        select.append(f"{quote(color)} AS color")
        group.append("3")
    if chart.y2 is not None and chart.y2.field in cols and chart.y2.agg in AGG_SQL:
        select.append(f"{AGG_SQL[chart.y2.agg].format(quote(chart.y2.field))} AS y2")
    select += [
        f"{AGG_SQL[tooltip_agg(cols[name])].format(quote(name))} AS {alias}" for alias, name in tips
    ]
    return (
        f"SELECT {', '.join(select)} FROM {source}{where_sql} GROUP BY {', '.join(group)}",
        params,
    )


def _order(chart: Chart, has_color: bool) -> str:
    if chart.type == "kpi":
        return ""
    if chart.sort is not None:
        key = "y" if chart.sort.by == "y" else "x"
        tail = ", color" if has_color else ""
        return f" ORDER BY {key} {chart.sort.dir.upper()} NULLS LAST{tail}"
    return " ORDER BY x NULLS LAST" + (", color NULLS LAST" if has_color else "")


def parquet_source(path: Path) -> str:
    return "read_parquet('" + str(path).replace("'", "''") + "')"


def source_sql(path: Path, profile: dict[str, Any]) -> str:
    """The rows of a data file, with its calculated fields as extra columns."""
    calcs = [c for c in profile["columns"] if c.get("sql")]
    if not calcs:
        return parquet_source(path)
    extra = ", ".join(f"{c['sql']} AS {quote(c['name'])}" for c in calcs)
    return f"(SELECT *, {extra} FROM {parquet_source(path)})"


def _window_order(chart: Chart) -> str:
    """The order a table calculation runs along: the chart's marks, as they're shown."""
    if chart.sort is not None:
        key = "y" if chart.sort.by == "y" else "x"
        return f"{key} {chart.sort.dir.upper()} NULLS LAST"
    return "x ASC NULLS LAST"


def table_calc_sql(chart: Chart, sql: str) -> str:
    """``sql`` with ``y`` replaced by the chart's table calculation and the measure kept as
    ``base`` (docs/spec.md section 5.8), the same results as Tableau's quick table calcs:
    percent of total, rank (competition, highest first), running total, percent difference
    from the previous mark ((y - previous) / |previous|)."""
    order = _window_order(chart)
    expr = {
        "pct_total": "y / NULLIF(sum(y) OVER (), 0)",
        "rank": "CAST(rank() OVER (ORDER BY y DESC NULLS LAST) AS BIGINT)",
        "running_total": f"sum(y) OVER (ORDER BY {order} ROWS BETWEEN UNBOUNDED PRECEDING "
        "AND CURRENT ROW)",
        "pct_diff": f"(y - lag(y) OVER (ORDER BY {order})) / "
        f"NULLIF(abs(lag(y) OVER (ORDER BY {order})), 0)",
    }[chart.calc or ""]
    return f"SELECT * REPLACE ({expr} AS y), y AS base FROM ({sql})"


def _quantile(values: list[float], q: float) -> float:
    """Linear between the closest ranks, as Tableau's percentiles."""
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q
    low = int(pos)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


def line_values(spec: Spec, chart: Chart, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each reference line's value(s), over the chart's marks (Tableau's per-table scope)."""
    ys = [float(r["y"]) for r in rows if isinstance(r.get("y"), int | float)]
    out: list[dict[str, Any]] = []
    for line in chart.lines:
        values: list[float] = []
        if line.kind == "constant" and line.value is not None:
            values = [line.value]
        elif line.kind == "parameter":
            param = spec.parameter(line.parameter or "")
            if param is not None and isinstance(param.value, int | float):
                values = [float(param.value)]
        elif ys:
            if line.kind == "average":
                values = [sum(ys) / len(ys)]
            elif line.kind == "median":
                values = [_quantile(ys, 0.5)]
            elif line.kind == "min":
                values = [min(ys)]
            elif line.kind == "max":
                values = [max(ys)]
            elif line.kind == "quartiles":
                values = [_quantile(ys, q) for q in (0.25, 0.5, 0.75)]
        out.append({"kind": line.kind, "label": line.label, "values": values})
    return out


def chart_rows(
    con: duckdb.DuckDBPyConnection, spec: Spec, chart: Chart, profile: dict[str, Any], path: Path
) -> dict[str, Any]:
    sql, params = chart_sql(spec, chart, profile, source_sql(path, profile))
    if chart.calc is not None and chart.type not in ("kpi", "scatter"):
        sql = table_calc_sql(chart, sql)
    has_color = chart.color.field is not None and chart.type not in (
        "kpi",
        "map",
        "histogram",
        *PARTS_TYPES,
    )
    count = con.execute(f"SELECT count(*) FROM ({sql})", params).fetchone()[0]
    truncated = count > MAX_ROWS
    if truncated:
        sql = f"SELECT * FROM ({sql}) ORDER BY y DESC NULLS LAST LIMIT {MAX_ROWS}"
    result = con.execute(f"SELECT * FROM ({sql}){_order(chart, has_color)}", params)
    names = [d[0] for d in result.description]
    rows = [{k: plain(v) for k, v in zip(names, row, strict=True)} for row in result.fetchall()]
    out: dict[str, Any] = {"rows": rows, "truncated": truncated}
    if chart.lines:
        out["lines"] = line_values(spec, chart, rows)
    if chart.type == "kpi" and chart.x is not None:
        out["series"] = trend_rows(con, spec, chart, profile, path)
    return out


def trend_rows(
    con: duckdb.DuckDBPyConnection, spec: Spec, chart: Chart, profile: dict[str, Any], path: Path
) -> list[dict[str, Any]]:
    """A number card's trend (docs/spec.md 5.7): its number per date period, oldest first, the
    last MAX_TREND periods. The card's change is the last period against the one before."""
    line = chart.model_copy(update={"type": "line", "sort": None, "y2": None, "tooltip": [],
                                    "calc": None})  # fmt: skip
    sql, params = chart_sql(spec, line, profile, source_sql(path, profile))
    result = con.execute(
        f"SELECT * FROM (SELECT * FROM ({sql}) WHERE x IS NOT NULL ORDER BY x DESC LIMIT "
        f"{MAX_TREND}) ORDER BY x",
        params,
    )
    return [{"x": plain(x), "y": plain(y)} for x, y in result.fetchall()]


def dashboard_data(
    spec: Spec, profiles: dict[str, Any], paths: dict[str, Path] | Path
) -> dict[str, Any]:
    """Every chart's rows, each from its own data source's Parquet copy.

    ``profiles`` and ``paths`` are by source key; one profile and one path mean one source."""
    profiles = fields.effective(spec, as_profiles(profiles))
    if isinstance(paths, Path):
        paths = {FIRST_SOURCE: paths}
    con = duckdb.connect()
    try:
        return {
            c.id: chart_rows(con, spec, c, profiles[c.source], paths[c.source]) for c in spec.charts
        }
    finally:
        con.close()
