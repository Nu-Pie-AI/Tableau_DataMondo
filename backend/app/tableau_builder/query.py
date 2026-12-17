"""Chart data (docs/spec.md section 5.3): one DuckDB query per chart on the Parquet copy.

Every number on screen comes from here, never from the model. Field names are checked against
the profile before a query is built (``ops.check_spec``) and are always quoted; filter values
are bound as parameters, never written into the SQL.

The same meanings are used in the Tableau file: SUM, AVG, COUNT (non-null), COUNTD, MIN, MAX;
dates truncated to the year, quarter, month, week (starting Monday) or day; null groups kept.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import duckdb
from dateutil.relativedelta import relativedelta

from app.tableau_builder import fields
from app.tableau_builder.ingest import quote
from app.tableau_builder.profile import plain
from app.tableau_builder.spec import FIRST_SOURCE, Chart, Filter, Spec, as_profiles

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


def filter_sql(f: Filter, cols: dict[str, dict[str, Any]], params: list[Any]) -> str | None:
    col = cols[f.field]
    q = quote(f.field)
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


def x_sql(chart: Chart, cols: dict[str, dict[str, Any]]) -> str:
    assert chart.x is not None
    q = quote(chart.x.field)
    if chart.x.date_part and cols[chart.x.field]["type"] in ("date", "datetime"):
        return f"CAST(date_trunc('{chart.x.date_part}', {q}) AS DATE)"
    return q


def chart_sql(spec: Spec, chart: Chart, profile: dict[str, Any], source: str) -> tuple[str, list]:
    """The query for one chart: columns ``x``, ``y`` and ``color`` where used."""
    cols = {c["name"]: c for c in profile["columns"]}
    params: list[Any] = []
    # Dashboard filters apply to the charts of their data source, as in Tableau.
    applies = [f for f in spec.filters if f.source == chart.source] + chart.filters
    where = [s for f in applies if (s := filter_sql(f, cols, params))]
    where_sql = f" WHERE {' AND '.join(where)}" if where else ""
    yq = quote(chart.y.field)
    color = chart.color.field if chart.type not in ("kpi", "map", "pie") else None

    if chart.type == "kpi":
        return f"SELECT {AGG_SQL[chart.y.agg].format(yq)} AS y FROM {source}{where_sql}", params

    if chart.type == "scatter":
        select = [f"{quote(chart.x.field)} AS x", f"{yq} AS y"]  # type: ignore[union-attr]
        if color:
            select.append(f"{quote(color)} AS color")
        return f"SELECT {', '.join(select)} FROM {source}{where_sql}", params

    select = [f"{x_sql(chart, cols)} AS x", f"{AGG_SQL[chart.y.agg].format(yq)} AS y"]
    group = ["1"]
    if color:
        select.append(f"{quote(color)} AS color")
        group.append("3")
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


def chart_rows(
    con: duckdb.DuckDBPyConnection, spec: Spec, chart: Chart, profile: dict[str, Any], path: Path
) -> dict[str, Any]:
    sql, params = chart_sql(spec, chart, profile, source_sql(path, profile))
    has_color = chart.color.field is not None and chart.type not in ("kpi", "map", "pie")
    count = con.execute(f"SELECT count(*) FROM ({sql})", params).fetchone()[0]
    truncated = count > MAX_ROWS
    if truncated:
        sql = f"SELECT * FROM ({sql}) ORDER BY y DESC NULLS LAST LIMIT {MAX_ROWS}"
    result = con.execute(f"SELECT * FROM ({sql}){_order(chart, has_color)}", params)
    names = [d[0] for d in result.description]
    rows = [{k: plain(v) for k, v in zip(names, row, strict=True)} for row in result.fetchall()]
    out: dict[str, Any] = {"rows": rows, "truncated": truncated}
    if chart.type == "kpi" and chart.x is not None:
        out["series"] = trend_rows(con, spec, chart, profile, path)
    return out


def trend_rows(
    con: duckdb.DuckDBPyConnection, spec: Spec, chart: Chart, profile: dict[str, Any], path: Path
) -> list[dict[str, Any]]:
    """A number card's trend (docs/spec.md 5.7): its number per date period, oldest first, the
    last MAX_TREND periods. The card's change is the last period against the one before."""
    line = chart.model_copy(update={"type": "line", "sort": None})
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
