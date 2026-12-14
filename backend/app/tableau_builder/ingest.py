"""Read an uploaded data file into a clean Parquet copy (docs/spec.md sections 4, 5.1).

Pure code, no AI. Delimited text (.csv, .tsv, .txt) goes through DuckDB's sniffer (types, dates,
delimiter). Excel and OpenDocument sheets (.xlsx, .xlsm, .xlsb, .xls, .ods) go through pandas
with the calamine reader, which reads cell values only (macros never run); the first row with
mostly filled cells is the header, blank rows and columns are dropped, and each column gets one
type. JSON (an array of records, or one record per line) and Parquet are read by DuckDB and their
column types mapped to the six the agent knows; nested values are refused. Headers are cleaned
the same way for all, so the profile, the preview and the Tableau file all use the same names.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import pandas as pd

from app.core.exceptions import AppException

TEXT = (".csv", ".tsv", ".txt")
SHEETS = (".xlsx", ".xlsm", ".xlsb", ".xls", ".ods")
JSON = (".json", ".jsonl", ".ndjson")
PARQUET = (".parquet",)
EXTENSIONS = TEXT + SHEETS + JSON + PARQUET
TYPES_MESSAGE = (
    "Upload a data file: CSV or text (.csv, .tsv, .txt), Excel (.xlsx, .xlsm, .xlsb, .xls), "
    "OpenDocument (.ods), JSON (.json, .jsonl, .ndjson) or Parquet (.parquet)."
)
MAX_ROWS = 1_000_000
MAX_COLUMNS = 200
MAX_NAME = 100


@dataclass
class Ingested:
    rows: int
    columns: list[str]
    sheet: str | None = None
    sheets: list[str] = field(default_factory=list)


def extension_of(file_name: str) -> str:
    ext = Path(file_name).suffix.lower()
    if ext not in EXTENSIONS:
        raise AppException("file_type", TYPES_MESSAGE, 415)
    return ext


def clean_headers(raw: list[object]) -> list[str]:
    """Trimmed names; blank ones ``Column N``; repeats get `` (2)``, `` (3)``."""
    names: list[str] = []
    seen: dict[str, int] = {}
    for index, value in enumerate(raw, start=1):
        text = "" if value is None or (isinstance(value, float) and pd.isna(value)) else str(value)
        name = re.sub(r"\s+", " ", text).strip()[:MAX_NAME] or f"Column {index}"
        key = name.casefold()
        if key in seen:
            seen[key] += 1
            name = f"{name} ({seen[key]})"
            key = name.casefold()
        seen.setdefault(key, 1)
        names.append(name)
    return names


def quote(name: str) -> str:
    """A DuckDB identifier. Names come from the file, so they are always quoted."""
    return '"' + name.replace('"', '""') + '"'


def _limits(rows: int, columns: int) -> None:
    if rows == 0 or columns == 0:
        raise AppException("file_empty", "The file has no rows we could read.", 422)
    if rows > MAX_ROWS:
        raise AppException("too_many_rows", f"The file has more than {MAX_ROWS:,} rows.", 422)
    if columns > MAX_COLUMNS:
        raise AppException(
            "too_many_columns", f"The file has more than {MAX_COLUMNS} columns.", 422
        )


def _unreadable() -> AppException:
    return AppException(
        "file_unreadable",
        "We couldn't read this file. Save it as CSV or .xlsx and try again.",
        422,
    )


# ---- CSV ---------------------------------------------------------------------------------


def _utf8(data: bytes) -> bytes:
    """CSV files from Excel are often Windows-1252; DuckDB reads UTF-8."""
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    try:
        data.decode("utf-8")
        return data
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace").encode("utf-8")


def csv_to_parquet(data: bytes, target: Path) -> Ingested:
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "upload.csv"
        source.write_bytes(_utf8(data))
        con = duckdb.connect()
        try:
            reader = (
                f"read_csv({_sql_string(str(source))}, header=true, sample_size=-1, "
                "null_padding=true, ignore_errors=false)"
            )
            described = con.execute(f"DESCRIBE SELECT * FROM {reader}").fetchall()
            raw_names = [row[0] for row in described]
            names = clean_headers(_header_line(con, source, len(raw_names)) or raw_names)
            _limits(1, len(names))  # columns first: cheap
            select = ", ".join(
                f"{quote(raw)} AS {quote(name)}" for raw, name in zip(raw_names, names, strict=True)
            )
            rows = con.execute(f"SELECT count(*) FROM {reader}").fetchone()[0]
            _limits(rows, len(names))
            target.parent.mkdir(parents=True, exist_ok=True)
            con.execute(
                f"COPY (SELECT {select} FROM {reader}) TO {_sql_string(str(target))} "
                "(FORMAT parquet)"
            )
        except AppException:
            raise
        except duckdb.Error:
            raise _unreadable() from None
        finally:
            con.close()
    return Ingested(rows=rows, columns=names)


def _header_line(con: duckdb.DuckDBPyConnection, source: Path, width: int) -> list[str] | None:
    """The header as written: DuckDB renames blank headers ``column1``; we want ``Column 2``."""
    delimiter, quote_char = con.execute(
        f"SELECT Delimiter, Quote FROM sniff_csv({_sql_string(str(source))})"
    ).fetchone()
    with source.open(newline="", encoding="utf-8", errors="replace") as f:
        reader = csv.reader(
            f,
            delimiter=delimiter if len(delimiter) == 1 else ",",
            quotechar=quote_char if len(quote_char) == 1 else '"',
        )
        header = next(reader, None)
    return header if header is not None and len(header) == width else None


def _sql_string(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


# ---- Excel -------------------------------------------------------------------------------


def sheet_names(data: bytes) -> list[str]:
    try:
        return list(pd.ExcelFile(io.BytesIO(data), engine="calamine").sheet_names)
    except Exception:
        raise _unreadable() from None


def _read_sheet(data: bytes, sheet: str) -> pd.DataFrame:
    try:
        frame = pd.read_excel(
            io.BytesIO(data), sheet_name=sheet, header=None, engine="calamine", dtype=object
        )
    except Exception:
        raise _unreadable() from None
    return frame.dropna(how="all").dropna(axis=1, how="all")


def _header_row(frame: pd.DataFrame) -> int:
    """The first row with at least half its cells filled: titles above a table are skipped."""
    width = frame.shape[1]
    for position in range(min(len(frame), 20)):
        if frame.iloc[position].notna().sum() * 2 >= width:
            return position
    return 0


def _typed(series: pd.Series) -> pd.Series:
    """One type per column: numbers, dates, booleans or text, in that order of preference."""
    values = series.dropna()
    if values.empty:
        return series.astype("string")
    if values.map(lambda v: isinstance(v, bool)).all():
        return series.astype("boolean")
    if values.map(lambda v: isinstance(v, int | float) and not isinstance(v, bool)).all():
        numbers = pd.to_numeric(series, errors="coerce")
        whole = numbers.dropna()
        if (whole == whole.round()).all() and whole.abs().max() < 2**53:
            return numbers.astype("Int64")
        return numbers.astype("float64")
    if values.map(lambda v: isinstance(v, pd.Timestamp | dt.datetime)).all():
        stamps = pd.to_datetime(series, errors="coerce")
        if (stamps.dropna() == stamps.dropna().dt.normalize()).all():
            return stamps.dt.date.astype("object").where(stamps.notna(), None)
        return stamps
    if values.map(lambda v: isinstance(v, dt.date)).all():
        return series.where(series.notna(), None)
    return series.map(lambda v: None if v is None or pd.isna(v) else str(v)).astype("string")


def excel_to_parquet(data: bytes, target: Path, sheet: str | None) -> Ingested:
    sheets = sheet_names(data)
    if sheet is not None and sheet not in sheets:
        raise AppException("sheet_not_found", f"The file has no sheet named {sheet!r}.", 422)
    candidates = [sheet] if sheet is not None else sheets
    frame = pd.DataFrame()
    chosen = None
    for name in candidates:
        frame = _read_sheet(data, name)
        if not frame.empty:
            chosen = name
            break
    if chosen is None:
        raise AppException("file_empty", "The file has no rows we could read.", 422)
    header = _header_row(frame)
    names = clean_headers(list(frame.iloc[header]))
    body = frame.iloc[header + 1 :].reset_index(drop=True)
    body.columns = names
    _limits(len(body), len(names))
    clean = pd.DataFrame({name: _typed(body[name]) for name in names})
    target.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    try:
        con.register("upload", clean)
        con.execute(f"COPY (SELECT * FROM upload) TO {_sql_string(str(target))} (FORMAT parquet)")
    except duckdb.Error:
        raise _unreadable() from None
    finally:
        con.close()
    return Ingested(rows=len(clean), columns=names, sheet=chosen, sheets=sheets)


# ---- JSON and Parquet --------------------------------------------------------------------

_INTEGERS = ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "UTINYINT", "USMALLINT", "UINTEGER")
_NUMBERS = ("FLOAT", "DOUBLE", "REAL", "HUGEINT", "UBIGINT", "UHUGEINT")


def _nested() -> AppException:
    return AppException(
        "file_nested",
        "This file has nested values (lists or objects inside a field). Flatten it to one value "
        "per field, or save it as CSV, and try again.",
        422,
    )


def _as_one_of_six(raw: str, duck_type: str) -> str:
    """A select expression giving a column one of the agent's six types (profile.column_type)."""
    t = duck_type.upper()
    column = quote(raw)
    if t.endswith("]") or t.startswith(("STRUCT", "MAP", "UNION", "LIST")):
        raise _nested()
    if t in ("BOOLEAN", "DATE", "VARCHAR"):
        return column
    if t in _INTEGERS:
        return f"CAST({column} AS BIGINT)"
    if t in _NUMBERS or t.startswith("DECIMAL"):
        return f"CAST({column} AS DOUBLE)"  # past BIGINT's range they stay numbers, not text
    if t in ("TIMESTAMP WITH TIME ZONE", "TIMESTAMPTZ"):
        return f"timezone('UTC', {column})"  # Tableau extracts have no time zones: UTC
    if t.startswith("TIMESTAMP"):
        return f"CAST({column} AS TIMESTAMP)"
    return f"CAST({column} AS VARCHAR)"  # time of day, UUID, enum, JSON text and the like


def _relation_to_parquet(reader: str, target: Path) -> Ingested:
    """Copy what ``reader`` (a DuckDB table function) reads, with clean names and six types."""
    con = duckdb.connect()
    try:
        described = con.execute(f"DESCRIBE SELECT * FROM {reader}").fetchall()
        names = clean_headers([row[0] for row in described])
        _limits(1, len(names))
        select = ", ".join(
            f"{_as_one_of_six(row[0], row[1])} AS {quote(name)}"
            for row, name in zip(described, names, strict=True)
        )
        rows = con.execute(f"SELECT count(*) FROM {reader}").fetchone()[0]
        _limits(rows, len(names))
        target.parent.mkdir(parents=True, exist_ok=True)
        con.execute(
            f"COPY (SELECT {select} FROM {reader}) TO {_sql_string(str(target))} (FORMAT parquet)"
        )
    except AppException:
        raise
    except duckdb.Error:
        raise _unreadable() from None
    finally:
        con.close()
    return Ingested(rows=rows, columns=names)


def json_to_parquet(data: bytes, target: Path) -> Ingested:
    """An array of records, or one record per line; a lone record is one row."""
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "upload.json"
        source.write_bytes(data.removeprefix(b"\xef\xbb\xbf"))
        reader = (
            f"read_json({_sql_string(str(source))}, format='auto', records=true, sample_size=-1)"
        )
        return _relation_to_parquet(reader, target)


def parquet_to_parquet(data: bytes, target: Path) -> Ingested:
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "upload.parquet"
        source.write_bytes(data)
        return _relation_to_parquet(f"read_parquet({_sql_string(str(source))})", target)


def to_parquet(data: bytes, file_name: str, target: Path, sheet: str | None = None) -> Ingested:
    ext = extension_of(file_name)
    if ext in TEXT:
        return csv_to_parquet(data, target)
    if ext in JSON:
        return json_to_parquet(data, target)
    if ext in PARQUET:
        return parquet_to_parquet(data, target)
    return excel_to_parquet(data, target, sheet)
