"""Cleaning a data file (docs/spec.md section 4.5), pure DuckDB.

Every fix is found from the values alone, never from column names: spaces around text, text
that reads as dates, text that reads as amounts, empty values and repeated rows. Applying
fixes writes a new Parquet file; the file that was cleaned never changes, so earlier versions
of a dashboard (and other dashboards) keep reading it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb

from app.core.exceptions import AppException
from app.tableau_builder.ingest import quote

ACTIONS = ("trim", "dates", "currency", "fill", "drop_empty", "dedupe")
METHODS = ("median", "mode", "value")
MAX_ACTIONS = 20
EXAMPLES = 3
# A text field is offered as dates or amounts when at least this share of its values read so.
READS_AS = 0.9
NUMERIC = ("integer", "number")

# Day-first is listed before month-first, so a tie (every day 12 or less) reads day-first.
_DAYS = [
    "%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%d.%m.%Y",
    "%d %b %Y", "%b %d %Y", "%b %d, %Y", "%B %d, %Y", "%d %B %Y", "%Y%m%d",
]  # fmt: skip
DATE_FORMATS = [*_DAYS, *(f"{d} %H:%M" for d in _DAYS[:6]), *(f"{d} %H:%M:%S" for d in _DAYS[:6])]
_SIGN = "[$€£¥₹]|[A-Z]{3}"
# Digits with an optional sign or code before or after, grouping marks, a minus or brackets.
AMOUNT = rf"^\(?\s*[-+]?\s*({_SIGN})?\s*[-+]?\s*[0-9][0-9.,\s]*\s*({_SIGN})?\s*\)?$"
# What says a value is an amount and not a plain number written as text (a zip code, say).
AMOUNT_MARK = rf"({_SIGN})|[0-9],[0-9]{{3}}|^\(.*\)$"


def _parquet(path: Path) -> str:
    return "read_parquet('" + str(path).replace("'", "''") + "')"


def _text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _formats(formats: list[str]) -> str:
    return "[" + ", ".join(_text(f) for f in formats) + "]"


def _columns(profile: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["name"]: c for c in profile["columns"] if not c.get("formula")}


def _examples(con: duckdb.DuckDBPyConnection, source: str, q: str, where: str) -> list[Any]:
    rows = con.execute(
        f"SELECT DISTINCT {q} FROM {source} WHERE {where} ORDER BY 1 LIMIT {EXAMPLES}"
    ).fetchall()
    return [r[0] for r in rows]


def _date_order(con: duckdb.DuckDBPyConnection, source: str, q: str) -> tuple[list[str], int]:
    """The formats that read this field's values, the one reading the most first, and how many
    values they read together."""
    counts = con.execute(
        "SELECT "
        + ", ".join(
            f"count(*) FILTER (WHERE try_strptime(trim({q}), {_text(f)}) IS NOT NULL)"
            for f in DATE_FORMATS
        )
        + f" FROM {source}"
    ).fetchone()
    ranked = [
        f for n, f in sorted(zip(counts, DATE_FORMATS, strict=True), key=lambda p: -p[0]) if n
    ]
    if not ranked:
        return [], 0
    read = con.execute(
        f"SELECT count(*) FROM {source} "
        f"WHERE try_strptime(trim({q}), {_formats(ranked)}) IS NOT NULL"
    ).fetchone()[0]
    return ranked, read


def _comma_decimal(con: duckdb.DuckDBPyConnection, source: str, q: str) -> bool:
    """A comma is the decimal mark when every value with one ends in it and one or two digits
    (then points group thousands); otherwise commas group thousands."""
    with_comma, decimal = con.execute(
        f"SELECT count(*) FILTER (WHERE {q} LIKE '%,%'), "
        f"count(*) FILTER (WHERE regexp_matches(trim({q}), ',[0-9]{{1,2}}[^0-9]*$')) "
        f"FROM {source} WHERE regexp_matches(trim({q}), {_text(AMOUNT)})"
    ).fetchone()
    return with_comma > 0 and with_comma == decimal


def _amount_sql(q: str, comma_decimal: bool) -> str:
    digits = f"regexp_replace(trim({q}), '[^0-9.,]', '', 'g')"
    plain = (
        f"replace(replace({digits}, '.', ''), ',', '.')"
        if comma_decimal
        else f"replace({digits}, ',', '')"
    )
    negative = f"(trim({q}) LIKE '(%)' OR contains({q}, '-'))"
    return (
        f"CASE WHEN regexp_matches(trim({q}), {_text(AMOUNT)}) "
        f"THEN TRY_CAST({plain} AS DOUBLE) * (CASE WHEN {negative} THEN -1 ELSE 1 END) END"
    )


def suggestions(path: Path, profile: dict[str, Any]) -> list[dict[str, Any]]:
    """The fixes this file could use, each with how many values or rows it changes."""
    source = _parquet(path)
    out: list[dict[str, Any]] = []
    con = duckdb.connect()
    try:
        rows = con.execute(f"SELECT count(*) FROM {source}").fetchone()[0]
        for name, col in _columns(profile).items():
            q = quote(name)
            filled = rows - (col.get("nulls") or 0)
            if col["type"] == "text" and filled:
                spaced = f"({q} <> trim({q}) OR trim({q}) = '')"
                n = con.execute(f"SELECT count(*) FROM {source} WHERE {spaced}").fetchone()[0]
                if n:
                    out.append({"action": "trim", "field": name, "count": n,
                                "examples": _examples(con, source, q, spaced)})  # fmt: skip
                ranked, read = _date_order(con, source, q)
                if ranked and read >= READS_AS * filled:
                    parsed = f"try_strptime(trim({q}), {_formats(ranked)}) IS NOT NULL"
                    out.append({"action": "dates", "field": name, "count": read,
                                "examples": _examples(con, source, q, parsed)})  # fmt: skip
                else:
                    amounts, marked = con.execute(
                        f"SELECT count(*) FILTER (WHERE regexp_matches(trim({q}), "
                        f"{_text(AMOUNT)})), count(*) FILTER (WHERE regexp_matches(trim({q}), "
                        f"{_text(AMOUNT_MARK)})) FROM {source}"
                    ).fetchone()
                    if amounts and marked and amounts >= READS_AS * filled:
                        is_amount = f"regexp_matches(trim({q}), {_text(AMOUNT)})"
                        out.append({"action": "currency", "field": name, "count": amounts,
                                    "examples": _examples(con, source, q, is_amount)})  # fmt: skip
            empty = col.get("nulls") or 0
            if 0 < empty < rows:
                methods = (["median"] if col["type"] in NUMERIC else []) + ["mode", "value"]
                out.append({"action": "fill", "field": name, "count": empty, "examples": [],
                            "methods": methods})  # fmt: skip
                out.append({"action": "drop_empty", "field": name, "count": empty,
                            "examples": []})  # fmt: skip
        distinct = con.execute(f"SELECT count(*) FROM (SELECT DISTINCT * FROM {source})")
        repeated = rows - distinct.fetchone()[0]
        if repeated:
            out.append({"action": "dedupe", "count": repeated, "examples": []})
    finally:
        con.close()
    return out


def _problem(message: str) -> AppException:
    return AppException("clean_action", message, 422)


def _check(actions: list[dict[str, Any]], cols: dict[str, dict[str, Any]]) -> None:
    if not 1 <= len(actions) <= MAX_ACTIONS:
        raise _problem(f"Pick 1 to {MAX_ACTIONS} fixes.")
    seen: set[tuple[str, str]] = set()
    for a in actions:
        action, field = a.get("action"), a.get("field")
        if action not in ACTIONS:
            raise _problem(f"There is no fix called {action!r}.")
        if action == "dedupe":
            continue
        if field not in cols:
            raise _problem(f"The file has no field {field!r}.")
        if (action, field) in seen:
            raise _problem(f"Each fix can be picked once per field ({field}).")
        seen.add((action, field))
        kind = cols[field]["type"]
        if action in ("trim", "dates", "currency") and kind != "text":
            raise _problem(f"{field} isn't text, so it can't be cleaned that way.")
        if action == "fill":
            method = a.get("method")
            if method not in METHODS:
                raise _problem(
                    "Fill empty values with the median, the most common value or a value."
                )
            if method == "median" and kind not in NUMERIC:
                raise _problem(f"{field} isn't a number field, so it has no median.")
            if method == "value" and a.get("value") in (None, ""):
                raise _problem(f"Type the value to fill {field} with.")


def apply(
    path: Path, profile: dict[str, Any], actions: list[dict[str, Any]], target: Path
) -> tuple[int, list[str], int]:
    """Writes the cleaned file to ``target``; answers its row count, what changed in plain
    words, and how many values or rows changed in all."""
    cols = _columns(profile)
    _check(actions, cols)
    source = _parquet(path)
    changes: list[str] = []
    total = 0
    con = duckdb.connect()
    try:
        con.execute(f"CREATE TABLE t AS SELECT * FROM {source}")
        for a in actions:
            action, field = a["action"], a.get("field")
            q = quote(field) if field else ""
            if action == "trim":
                n = con.execute(
                    f"UPDATE t SET {q} = NULLIF(trim({q}), '') "
                    f"WHERE {q} IS DISTINCT FROM NULLIF(trim({q}), '')"
                ).fetchone()[0]
                if n:
                    changes.append(f"Trimmed spaces in {_n(n, 'value')} of {field}.")
            elif action == "dates":
                ranked, read = _date_order(con, "t", q)
                filled = con.execute(f"SELECT count({q}) FROM t").fetchone()[0]
                if not read:
                    continue
                parse = f"try_strptime(trim({q}), {_formats(ranked)})"
                timed = con.execute(
                    f"SELECT count(*) FROM t WHERE {parse} <> CAST({parse} AS DATE)"
                ).fetchone()[0]
                kind = "TIMESTAMP" if timed else "DATE"
                con.execute(f"ALTER TABLE t ALTER {q} SET DATA TYPE {kind} USING "
                            f"CAST({parse} AS {kind})")  # fmt: skip
                n = read
                lost = filled - read
                words = "dates and times" if timed else "dates"
                changes.append(
                    f"Read {_n(read, 'value')} of {field} as {words}"
                    + (
                        f"; {_n(lost, 'value')} couldn't be read and are now empty."
                        if lost
                        else "."
                    )
                )
            elif action == "currency":
                filled = con.execute(f"SELECT count({q}) FROM t").fetchone()[0]
                amount = _amount_sql(q, _comma_decimal(con, "t", q))
                con.execute(f"ALTER TABLE t ALTER {q} SET DATA TYPE DOUBLE USING {amount}")
                n = con.execute(f"SELECT count({q}) FROM t").fetchone()[0]
                lost = filled - n
                changes.append(
                    f"Made {_n(n, 'value')} of {field} numbers"
                    + (
                        f"; {_n(lost, 'value')} couldn't be read and are now empty."
                        if lost
                        else "."
                    )
                )
            elif action == "fill":
                n = _fill(con, a, field, q, cols[field]["type"])
                if n:
                    changes.append(f"Filled {_n(n, 'empty value')} of {field} with {_how(a)}.")
            elif action == "drop_empty":
                n = con.execute(f"DELETE FROM t WHERE {q} IS NULL").fetchone()[0]
                if n:
                    changes.append(f"Dropped {_n(n, 'row')} with no {field}.")
            else:
                n = _dedupe(con)
                if n:
                    changes.append(f"Removed {_n(n, 'repeated row')}.")
            total += n
        target.parent.mkdir(parents=True, exist_ok=True)
        con.execute(f"COPY t TO {_text(str(target))} (FORMAT parquet)")
        rows = con.execute("SELECT count(*) FROM t").fetchone()[0]
    finally:
        con.close()
    return rows, changes, total


def _n(n: int, word: str) -> str:
    return f"{n:,} {word}" + ("" if n == 1 else "s")


def _how(a: dict[str, Any]) -> str:
    if a["method"] == "median":
        return "the median"
    if a["method"] == "mode":
        return "the most common value"
    return repr(str(a["value"]))


def _fill(con: duckdb.DuckDBPyConnection, a: dict[str, Any], field: str, q: str, kind: str) -> int:
    if a["method"] == "median":
        value = f"(SELECT quantile_disc({q}, 0.5) FROM t)"
    elif a["method"] == "mode":
        value = f"(SELECT mode({q}) FROM t)"
    else:
        duck = con.execute(f"SELECT typeof({q}) FROM t LIMIT 1").fetchone()
        typed = con.execute(
            f"SELECT TRY_CAST({_text(str(a['value']))} AS {duck[0] if duck else 'VARCHAR'})"
        ).fetchone()[0]
        if typed is None:
            raise _problem(f"{a['value']!r} isn't a {kind} value, so it can't fill {field}.")
        value = f"TRY_CAST({_text(str(a['value']))} AS {duck[0]})"
    return con.execute(f"UPDATE t SET {q} = {value} WHERE {q} IS NULL").fetchone()[0]


def _dedupe(con: duckdb.DuckDBPyConnection) -> int:
    before = con.execute("SELECT count(*) FROM t").fetchone()[0]
    names = [r[0] for r in con.execute("DESCRIBE t").fetchall()]
    every = ", ".join(quote(n) for n in names)
    con.execute(
        "CREATE OR REPLACE TABLE t AS SELECT * EXCLUDE (__row) FROM ("
        "SELECT *, row_number() OVER () AS __row FROM t) "
        f"QUALIFY row_number() OVER (PARTITION BY {every} ORDER BY __row) = 1 ORDER BY __row"
    )
    return before - con.execute("SELECT count(*) FROM t").fetchone()[0]
