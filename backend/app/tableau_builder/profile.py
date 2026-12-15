"""Dataset profile (docs/spec.md section 5.1): column types, roles, counts, ranges, common
values and place columns, from the clean Parquet copy. Pure code, no AI."""

from __future__ import annotations

import datetime as dt
import decimal
from pathlib import Path
from typing import Any

import duckdb

from app.tableau_builder import geo
from app.tableau_builder.ingest import quote

TOP_VALUES = 20
# Columns whose distinct values are read for place detection (more than this: not a place list).
GEO_MAX_DISTINCT = 400


def column_type(duck_type: str) -> str:
    t = duck_type.upper()
    if t in ("BOOLEAN", "BOOL"):
        return "boolean"
    if t in ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT",
             "UINTEGER", "UBIGINT"):  # fmt: skip
        return "integer"
    if t in ("FLOAT", "DOUBLE", "REAL") or t.startswith("DECIMAL"):
        return "number"
    if t == "DATE":
        return "date"
    if t.startswith("TIMESTAMP"):
        return "datetime"
    return "text"


def plain(value: Any) -> Any:
    """A JSON-friendly value."""
    if isinstance(value, dt.datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, float) and value != value:  # NaN
        return None
    return value


def _role(kind: str, distinct: int, rows: int, low: Any, high: Any) -> str:
    if kind == "number":
        return "measure"
    if kind != "integer":
        return "dimension"
    if rows >= 20 and distinct == rows:  # every value different: an id
        return "dimension"
    if low is not None and high is not None and 1900 <= low and high <= 2100:  # years
        return "dimension"
    return "measure"


def profile_parquet(path: Path) -> dict[str, Any]:
    con = duckdb.connect()
    try:
        source = f"read_parquet('{str(path).replace(chr(39), chr(39) * 2)}')"
        return profile_relation(con, source)
    finally:
        con.close()


def profile_calc(path: Path, name: str, sql: str) -> dict[str, Any]:
    """The profile entry of a calculated field: its values worked out over the whole file."""
    con = duckdb.connect()
    try:
        parquet = f"read_parquet('{str(path).replace(chr(39), chr(39) * 2)}')"
        relation = f"(SELECT {sql} AS {quote(name)} FROM {parquet})"
        return profile_relation(con, relation)["columns"][0]
    finally:
        con.close()


def profile_relation(con: duckdb.DuckDBPyConnection, source: str) -> dict[str, Any]:
    described = con.execute(f"DESCRIBE SELECT * FROM {source}").fetchall()
    rows = con.execute(f"SELECT count(*) FROM {source}").fetchone()[0]
    columns = []
    for name, duck_type, *_ in described:
        kind = column_type(duck_type)
        q = quote(name)
        ranged = kind in ("integer", "number", "date", "datetime")
        stats = con.execute(
            f"SELECT count(*) - count({q}), count(DISTINCT {q})"
            + (f", min({q}), max({q})" if ranged else ", NULL, NULL")
            + f" FROM {source}"
        ).fetchone()
        nulls, distinct, low, high = stats
        top = None
        if kind in ("text", "boolean"):
            top = [
                {"value": plain(v), "count": c}
                for v, c in con.execute(
                    f"SELECT {q}, count(*) AS c FROM {source} WHERE {q} IS NOT NULL "
                    f"GROUP BY 1 ORDER BY c DESC, 1 LIMIT {TOP_VALUES}"
                ).fetchall()
            ]
        place = None
        if kind == "text" and 2 <= distinct <= GEO_MAX_DISTINCT:
            values = [
                v for (v,) in con.execute(
                    f"SELECT DISTINCT {q} FROM {source} WHERE {q} IS NOT NULL"
                ).fetchall()
            ]  # fmt: skip
            place = geo.detect(values)
        columns.append(
            {
                "name": name,
                "type": kind,
                "role": _role(kind, distinct, rows, low, high),
                "nulls": nulls,
                "distinct": distinct,
                "min": plain(low),
                "max": plain(high),
                "top_values": top,
                "geo": place,
            }
        )
    return {"row_count": rows, "columns": columns}


def columns_by_name(profile: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["name"]: c for c in profile["columns"]}
