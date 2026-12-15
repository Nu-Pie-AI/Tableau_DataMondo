"""Parquet copy -> ``.hyper`` extract (Tableau Hyper API), table ``Extract.Extract``.

Column types come from the profile, so the extract, the ``.twb`` data source and the DuckDB
preview all agree: text, integer (BIG_INT), number (DOUBLE), date, datetime (TIMESTAMP),
boolean. Every column is nullable; nulls stay nulls.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
from tableauhyperapi import (
    NULLABLE,
    Connection,
    CreateMode,
    HyperProcess,
    Inserter,
    SqlType,
    TableDefinition,
    TableName,
    Telemetry,
)

from app.tableau_builder.ingest import quote

TABLE = TableName("Extract", "Extract")
SQL_TYPES = {
    "text": SqlType.text,
    "integer": SqlType.big_int,
    "number": SqlType.double,
    "date": SqlType.date,
    "datetime": SqlType.timestamp,
    "boolean": SqlType.bool,
}
BATCH = 50_000


def write_hyper(parquet: Path, profile: dict[str, Any], target: Path) -> int:
    """Writes the extract; answers the number of rows written."""
    columns = [c for c in profile["columns"] if not c.get("formula")]
    definition = TableDefinition(
        TABLE,
        [TableDefinition.Column(c["name"], SQL_TYPES[c["type"]](), NULLABLE) for c in columns],
    )
    select = ", ".join(
        f"CAST({quote(c['name'])} AS DOUBLE)" if c["type"] == "number" else quote(c["name"])
        for c in columns
    )
    source = "read_parquet('" + str(parquet).replace("'", "''") + "')"
    target.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    con = duckdb.connect()
    try:
        result = con.execute(f"SELECT {select} FROM {source}")
        with (
            HyperProcess(
                Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,
                parameters={"log_config": ""},
            ) as hyper,
            Connection(hyper.endpoint, target, CreateMode.CREATE_AND_REPLACE) as conn,
        ):
            conn.catalog.create_schema_if_not_exists("Extract")
            conn.catalog.create_table(definition)
            with Inserter(conn, definition) as inserter:
                while rows := result.fetchmany(BATCH):
                    inserter.add_rows(rows)
                    written += len(rows)
                inserter.execute()
    finally:
        con.close()
    return written
