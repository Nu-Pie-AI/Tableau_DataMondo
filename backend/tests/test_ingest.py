"""Reading uploads and profiling them (docs/spec.md sections 4 and 5.1)."""

from __future__ import annotations

import datetime as dt

import duckdb
import pytest

from app.core.exceptions import AppException
from app.tableau_builder import ingest
from app.tableau_builder.profile import profile_parquet
from tests.helpers import excel_bytes, ods_bytes, sample_parquet


def by_name(profile):
    return {c["name"]: c for c in profile["columns"]}


def test_headers_are_trimmed_named_and_made_unique():
    assert ingest.clean_headers(["  Sales ", None, "", "Sales", "sales", "A\n B"]) == [
        "Sales", "Column 2", "Column 3", "Sales (2)", "sales (3)", "A B",
    ]  # fmt: skip


def test_csv_profile_types_roles_and_places(tmp_path):
    _, profile = sample_parquet(tmp_path)
    cols = by_name(profile)
    assert profile["row_count"] == 600
    assert cols["Order Date"]["type"] == "date"
    assert cols["Sales"]["type"] == "number" and cols["Sales"]["role"] == "measure"
    assert cols["Quantity"]["type"] == "integer" and cols["Quantity"]["role"] == "measure"
    assert cols["Region"]["role"] == "dimension"
    assert {v["value"] for v in cols["Region"]["top_values"]} == {
        "West", "East", "Central", "South",
    }  # fmt: skip
    assert cols["State"]["geo"] == "state"
    assert cols["Region"]["geo"] is None
    assert cols["Discount"]["nulls"] == 12
    assert cols["Order Date"]["min"] == "2023-01-03"


def test_an_id_column_and_a_year_column_are_dimensions(tmp_path):
    rows = "id,year,amount\n" + "".join(f"{i},{2000 + i % 5},{i * 1.5}\n" for i in range(30))
    target = tmp_path / "d.parquet"
    ingest.to_parquet(rows.encode(), "x.csv", target)
    cols = by_name(profile_parquet(target))
    assert cols["id"]["role"] == "dimension"
    assert cols["year"]["role"] == "dimension"
    assert cols["amount"]["role"] == "measure"


def test_windows_1252_csv_is_read(tmp_path):
    data = "City,Amount\nMünchen,10\nZürich,5\n".encode("cp1252")
    target = tmp_path / "d.parquet"
    ingest.to_parquet(data, "x.csv", target)
    cities = duckdb.sql(f"SELECT City FROM '{target}' ORDER BY 1").fetchall()
    assert [c for (c,) in cities] == ["München", "Zürich"]


def test_excel_skips_title_rows_and_picks_the_first_sheet_with_data(tmp_path):
    data = excel_bytes({
        "Notes": [],
        "Orders": [
            ["Quarterly report", None, None],
            [None, None, None],
            ["Day", "Region", "Sales"],
            [dt.datetime(2024, 1, 5), "West", 10.5],
            [dt.datetime(2024, 2, 7), "East", 4],
        ],
        "Other": [["a"], [1]],
    })  # fmt: skip
    target = tmp_path / "d.parquet"
    read = ingest.to_parquet(data, "report.xlsx", target, None)
    assert read.sheet == "Orders"
    assert read.sheets == ["Notes", "Orders", "Other"]
    assert read.columns == ["Day", "Region", "Sales"]
    cols = by_name(profile_parquet(target))
    assert cols["Day"]["type"] == "date"
    assert cols["Sales"]["type"] == "number"
    assert cols["Region"]["type"] == "text"


def test_excel_named_sheet(tmp_path):
    data = excel_bytes({"A": [["x"], [1]], "B": [["y", "z"], [2, "q"]]})
    read = ingest.to_parquet(data, "f.xlsx", tmp_path / "d.parquet", "B")
    assert read.columns == ["y", "z"] and read.rows == 1
    with pytest.raises(AppException) as err:
        ingest.to_parquet(data, "f.xlsx", tmp_path / "e.parquet", "Missing")
    assert err.value.code == "sheet_not_found"


@pytest.mark.parametrize(
    ("data", "name", "code"),
    [
        (b"a,b\n1,2\n", "x.pdf", "file_type"),
        (b"a,b\n", "x.csv", "file_empty"),
        (b"not an excel file", "x.xlsx", "file_unreadable"),
    ],
)
def test_bad_files_get_clear_errors(tmp_path, data, name, code):
    with pytest.raises(AppException) as err:
        ingest.to_parquet(data, name, tmp_path / "d.parquet")
    assert err.value.code == code


def test_too_many_columns(tmp_path):
    header = ",".join(f"c{i}" for i in range(ingest.MAX_COLUMNS + 1))
    with pytest.raises(AppException) as err:
        ingest.to_parquet(f"{header}\n{header}\n".encode(), "x.csv", tmp_path / "d.parquet")
    assert err.value.code == "too_many_columns"


# The phase 1 gate: a set of differently shaped files read correctly.
SHAPES = [
    ("semicolons.csv", b"Day;Shop;Sales\n2024-01-01;A;10.5\n2024-01-02;B;3\n",
     {"Day": "date", "Shop": "text", "Sales": "number"}),
    ("tabs.csv", b"Shop\tUnits\nA\t3\nB\t4\n", {"Shop": "text", "Units": "integer"}),
    ("us_dates.csv", b"When,Amount\n01/31/2024,5\n12/01/2024,6\n02/15/2024,7\n",
     {"When": "date", "Amount": "integer"}),
    ("quoted.csv", b'Name,Note,Value\n"Smith, J","said ""hi""",1.5\nLee,ok,2\n',
     {"Name": "text", "Note": "text", "Value": "number"}),
    ("booleans.csv", b"Active,Score\ntrue,1\nfalse,2\ntrue,3\n",
     {"Active": "boolean", "Score": "integer"}),
    ("timestamps.csv", b"At,Reading\n2024-01-01 10:15:00,1.1\n2024-01-01 11:00:00,2.2\n",
     {"At": "datetime", "Reading": "number"}),
    ("blank_header.csv", b"Region,,Sales\nWest,x,1\nEast,y,2\n",
     {"Region": "text", "Column 2": "text", "Sales": "integer"}),
    ("bom.csv", b"\xef\xbb\xbfCity,Count\nParis,1\nRome,2\n", {"City": "text", "Count": "integer"}),
    ("nulls.csv", b"Shop,Sales\nA,\n,4\nB,5\n", {"Shop": "text", "Sales": "integer"}),
]  # fmt: skip


@pytest.mark.parametrize(("name", "data", "types"), SHAPES, ids=[s[0] for s in SHAPES])
def test_file_shapes(tmp_path, name, data, types):
    target = tmp_path / "d.parquet"
    ingest.to_parquet(data, name, target)
    cols = by_name(profile_parquet(target))
    assert {n: c["type"] for n, c in cols.items()} == types


# More formats: tab and pipe text, JSON, Parquet, more spreadsheet types.
FORMATS = [
    ("tabs.tsv", b"Shop\tUnits\nA\t3\nB\t4\n", {"Shop": "text", "Units": "integer"}),
    ("pipes.txt", b"Shop|Units|When\nA|3|2024-01-02\nB|4|2024-02-03\n",
     {"Shop": "text", "Units": "integer", "When": "date"}),
    ("records.json",
     b'[{"Shop":"A","Units":3,"When":"2024-01-02","Price":1.5,"On":true},'
     b'{"Shop":"B","Units":4,"When":"2024-02-03","Price":2,"On":false}]',
     {"Shop": "text", "Units": "integer", "When": "date", "Price": "number", "On": "boolean"}),
    ("lines.ndjson", b'{"Shop":"A","At":"2024-01-02 10:00:00"}\n{"Shop":"B","At":null}\n',
     {"Shop": "text", "At": "datetime"}),
    ("lines.jsonl", b'\xef\xbb\xbf{"Shop":"A","Units":1}\n{"Shop":"B","Units":2}\n',
     {"Shop": "text", "Units": "integer"}),
    ("one.json", b'{"Shop":"A","Units":3}', {"Shop": "text", "Units": "integer"}),
]  # fmt: skip


@pytest.mark.parametrize(("name", "data", "types"), FORMATS, ids=[f[0] for f in FORMATS])
def test_more_formats(tmp_path, name, data, types):
    target = tmp_path / "d.parquet"
    read = ingest.to_parquet(data, name, target)
    cols = by_name(profile_parquet(target))
    assert {n: c["type"] for n, c in cols.items()} == types
    assert read.rows == (1 if name == "one.json" else 2)


@pytest.mark.parametrize(
    "data",
    [b'[{"Shop":"A","tags":["x","y"]}]', b'[{"Shop":"A","address":{"city":"Lyon"}}]'],
)
def test_nested_json_is_refused_with_a_clear_message(tmp_path, data):
    with pytest.raises(AppException) as err:
        ingest.to_parquet(data, "x.json", tmp_path / "d.parquet")
    assert err.value.code == "file_nested"
    assert "nested" in err.value.message


def test_parquet_types_become_the_six_the_agent_knows(tmp_path):
    source = tmp_path / "in.parquet"
    duckdb.sql(
        "COPY (SELECT 'A' AS \"  Shop \", 3::TINYINT AS small,"
        " 12345678901234567890::UBIGINT AS big,"
        " 1.25::DECIMAL(10,2) AS price, TIMESTAMPTZ '2024-01-01 10:00:00+05' AS at,"
        " TIME '10:30' AS clock, DATE '2024-01-02' AS day, true AS ok)"
        f" TO '{source.as_posix()}' (FORMAT parquet)"
    )
    target = tmp_path / "d.parquet"
    read = ingest.to_parquet(source.read_bytes(), "x.parquet", target)
    assert read.columns[0] == "Shop"
    assert {n: c["type"] for n, c in by_name(profile_parquet(target)).items()} == {
        "Shop": "text", "small": "integer", "big": "number", "price": "number",
        "at": "datetime", "clock": "text", "day": "date", "ok": "boolean",
    }  # fmt: skip
    # Time zones become UTC: Tableau extracts have none.
    assert duckdb.sql(f'SELECT "at" FROM "{target.as_posix()}"').fetchone()[0] == dt.datetime(
        2024, 1, 1, 5, 0
    )


def test_nested_parquet_is_refused(tmp_path):
    source = tmp_path / "in.parquet"
    duckdb.sql(f"COPY (SELECT [1, 2] AS xs) TO '{source.as_posix()}' (FORMAT parquet)")
    with pytest.raises(AppException) as err:
        ingest.to_parquet(source.read_bytes(), "x.parquet", tmp_path / "d.parquet")
    assert err.value.code == "file_nested"


def test_xlsm_and_ods_are_read_like_excel(tmp_path):
    data = excel_bytes({"Data": [["Shop", "Units"], ["A", 3], ["B", 4]]})
    read = ingest.to_parquet(data, "book.xlsm", tmp_path / "m.parquet")
    assert (read.columns, read.rows, read.sheet) == (["Shop", "Units"], 2, "Data")
    read = ingest.to_parquet(ods_bytes([["Shop", "Units"], ["A", 3], ["B", 4.5]]), "book.ods",
                             tmp_path / "o.parquet")  # fmt: skip
    assert (read.columns, read.rows, read.sheet) == (["Shop", "Units"], 2, "Data")
    assert by_name(profile_parquet(tmp_path / "o.parquet"))["Units"]["type"] == "number"


@pytest.mark.parametrize(
    ("data", "name"), [(b"{not json", "x.json"), (b"not parquet", "x.parquet")]
)
def test_broken_json_and_parquet_are_unreadable(tmp_path, data, name):
    with pytest.raises(AppException) as err:
        ingest.to_parquet(data, name, tmp_path / "d.parquet")
    assert err.value.code == "file_unreadable"
