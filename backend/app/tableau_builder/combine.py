"""Linking and stacking data files (docs/spec.md section 4.3), pure DuckDB.

Both write a new Parquet file that becomes one more data source of the dashboard, with its own
extract in the workbook. So the numbers in the preview and in Tableau come from the same rows,
and the files that were combined stay as they were.

- Link: every row of the main file, with the matching row's columns from the other file (a
  left join). The other file must have one row per key, or rows would count twice.
- Stack: the rows of several files one after the other (a union by column name), with a column
  saying which file each row came from. Columns with the same name must hold the same kind of
  value.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from app.core.exceptions import AppException
from app.tableau_builder.ingest import quote

NUMERIC = ("integer", "number")
DATES = ("date", "datetime")


def _parquet(path: Path) -> str:
    return "read_parquet('" + str(path).replace("'", "''") + "')"


def _family(kind: str) -> str:
    return "number" if kind in NUMERIC else "date" if kind in DATES else kind


def _cols(profile: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["name"]: c for c in profile["columns"] if not c.get("formula")}


@dataclass(frozen=True)
class Side:
    path: Path
    profile: dict[str, Any]
    name: str  # the file's name, for messages and clashing column names


def link(main: Side, other: Side, keys: list[tuple[str, str]], target: Path) -> int:
    """Writes the linked file; answers its row count (the main file's)."""
    if not 1 <= len(keys) <= 3:
        raise AppException("link_keys", "Link the files on one to three fields.", 422)
    main_cols, other_cols = _cols(main.profile), _cols(other.profile)
    on: list[str] = []
    for left, right in keys:
        if left not in main_cols:
            raise AppException("link_field", f"{main.name} has no field {left!r}.", 422)
        if right not in other_cols:
            raise AppException("link_field", f"{other.name} has no field {right!r}.", 422)
        same = _family(main_cols[left]["type"]) == _family(other_cols[right]["type"])
        a, b = f"m.{quote(left)}", f"o.{quote(right)}"
        on.append(f"{a} = {b}" if same else f"CAST({a} AS VARCHAR) = CAST({b} AS VARCHAR)")
    right_keys = {r for _, r in keys}
    stem = Path(other.name).stem or "other"
    taken = set(main_cols)
    extra: list[str] = []
    for name in other_cols:
        if name in right_keys:
            continue
        shown, n = name, 2
        if shown in taken:
            shown = f"{name} ({stem})"
            while shown in taken:
                shown, n = f"{name} ({stem} {n})", n + 1
        taken.add(shown)
        extra.append(f"o.{quote(name)} AS {quote(shown)}")
    con = duckdb.connect()
    try:
        group = ", ".join(quote(r) for _, r in keys)
        repeated = con.execute(
            f"SELECT count(*) FROM (SELECT {group} FROM {_parquet(other.path)} "
            f"GROUP BY ALL HAVING count(*) > 1)"
        ).fetchone()[0]
        if repeated:
            raise AppException(
                "link_not_unique",
                f"{other.name} has more than one row for {repeated} of its "
                f"{' and '.join(r for _, r in keys)} values, so linking would count rows twice. "
                "Link on fields that name each row of it once.",
                422,
            )
        select = ", ".join(["m.*", *extra])
        sql = (
            f"SELECT {select} FROM {_parquet(main.path)} AS m "
            f"LEFT JOIN {_parquet(other.path)} AS o ON {' AND '.join(on)}"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        con.execute(f"COPY ({sql}) TO '{str(target).replace(chr(39), chr(39) * 2)}' "
                    "(FORMAT parquet)")  # fmt: skip
        return con.execute(f"SELECT count(*) FROM {_parquet(target)}").fetchone()[0]
    finally:
        con.close()


def stack(sides: list[Side], target: Path) -> int:
    """Writes the stacked file; answers its row count."""
    if len(sides) < 2:
        raise AppException("stack_files", "Pick at least two files to stack.", 422)
    kinds: dict[str, str] = {}
    for side in sides:
        for name, col in _cols(side.profile).items():
            family = _family(col["type"])
            if kinds.setdefault(name, family) != family:
                raise AppException(
                    "stack_types",
                    f"{name!r} holds {kinds[name]} values in one file and {family} values in "
                    f"{side.name}, so the files can't be stacked.",
                    422,
                )
    label = "File" if "File" not in kinds else "Source file"
    parts = [
        f"SELECT *, '{side.name.replace(chr(39), chr(39) * 2)}' AS {quote(label)} "
        f"FROM {_parquet(side.path)}"
        for side in sides
    ]
    con = duckdb.connect()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        sql = " UNION ALL BY NAME ".join(parts)
        con.execute(f"COPY ({sql}) TO '{str(target).replace(chr(39), chr(39) * 2)}' "
                    "(FORMAT parquet)")  # fmt: skip
        return con.execute(f"SELECT count(*) FROM {_parquet(target)}").fetchone()[0]
    finally:
        con.close()
