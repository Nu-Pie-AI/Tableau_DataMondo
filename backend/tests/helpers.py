"""Shared test helpers: the sample file, its profile and an Excel builder."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pandas as pd

from app.tableau_builder import ingest
from app.tableau_builder.profile import profile_parquet

DATA = Path(__file__).parent / "data"
SAMPLE_CSV = DATA / "sample.csv"


def sample_parquet(tmp: Path) -> tuple[Path, dict[str, Any]]:
    target = tmp / "data.parquet"
    ingest.to_parquet(SAMPLE_CSV.read_bytes(), "sample.csv", target)
    return target, profile_parquet(target)


def sample_frame() -> pd.DataFrame:
    return pd.read_csv(SAMPLE_CSV, parse_dates=["Order Date"])


def excel_bytes(sheets: dict[str, list[list[Any]]]) -> bytes:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for name, rows in sheets.items():
            pd.DataFrame(rows).to_excel(writer, sheet_name=name, header=False, index=False)
    return buffer.getvalue()
