"""Cleaning a data file into a new data source (docs/spec.md section 4.5)."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from app.tableau_builder import clean
from app.tableau_builder.profile import profile_parquet
from tests.conftest import ORG_B

MESSY = (
    "Region,Day,Price,Qty,Tag\n"
    ' East ,31/03/2024,"$1,234.50",10,a\n'
    "West,2024-04-01,€99.00,,b\n"
    "West,15 Apr 2024,(12.00),30,\n"
    "West,15 Apr 2024,(12.00),30,\n"
    "North,20/04/2024,USD 5,20,a\n"
)


def write(tmp_path: Path, csv: str) -> tuple[Path, dict]:
    source = tmp_path / "in.csv"
    source.write_text(csv, encoding="utf-8")
    target = tmp_path / "in.parquet"
    con = duckdb.connect()
    con.execute(
        f"COPY (SELECT * FROM read_csv('{source}', all_varchar=false)) TO '{target}' "
        "(FORMAT parquet)"
    )
    con.close()
    return target, profile_parquet(target)


def rows(path: Path) -> list[tuple]:
    con = duckdb.connect()
    try:
        return con.execute(f"SELECT * FROM read_parquet('{path}')").fetchall()
    finally:
        con.close()


def by_action(found: list[dict]) -> dict[tuple, dict]:
    return {(s["action"], s.get("field")): s for s in found}


def test_fixes_are_found_from_the_values(tmp_path):
    path, profile = write(tmp_path, MESSY)
    found = by_action(clean.suggestions(path, profile))
    assert found[("trim", "Region")]["count"] == 1
    assert found[("trim", "Region")]["examples"] == [" East "]
    assert found[("dates", "Day")]["count"] == 5
    assert found[("currency", "Price")]["count"] == 5
    assert found[("fill", "Qty")]["methods"] == ["median", "mode", "value"]
    assert found[("fill", "Tag")]["methods"] == ["mode", "value"]
    assert found[("drop_empty", "Tag")]["count"] == 2
    assert found[("dedupe", None)]["count"] == 1


def test_plain_numbers_written_as_text_are_not_amounts(tmp_path):
    # Zip codes: digits only, no sign and no grouping, so they stay text.
    path, profile = write(tmp_path, "Zip,Name\n'01234',a\n'02345',b\n")
    con = duckdb.connect()
    con.execute(f"COPY (SELECT trim(Zip, '''') AS Zip, Name FROM read_parquet('{path}')) TO "
                f"'{tmp_path / 'z.parquet'}' (FORMAT parquet)")  # fmt: skip
    con.close()
    zips = tmp_path / "z.parquet"
    found = by_action(clean.suggestions(zips, profile_parquet(zips)))
    assert ("currency", "Zip") not in found


def test_cleaning_writes_a_new_file_and_says_what_changed(tmp_path):
    path, profile = write(tmp_path, MESSY)
    before = rows(path)
    target = tmp_path / "out" / "data.parquet"
    actions = [
        {"action": "trim", "field": "Region"},
        {"action": "dates", "field": "Day"},
        {"action": "currency", "field": "Price"},
        {"action": "fill", "field": "Qty", "method": "median"},
        {"action": "dedupe"},
    ]
    count, changes, changed = clean.apply(path, profile, actions, target)
    assert rows(path) == before  # the file that was cleaned never changes
    assert count == 4 and changed > 0
    assert changes == [
        "Trimmed spaces in 1 value of Region.",
        "Read 5 values of Day as dates.",
        "Made 5 values of Price numbers.",
        "Filled 1 empty value of Qty with the median.",
        "Removed 1 repeated row.",
    ]
    out = profile_parquet(target)
    kinds = {c["name"]: c["type"] for c in out["columns"]}
    assert kinds["Day"] == "date" and kinds["Price"] == "number"
    data = rows(target)
    assert [r[0] for r in data] == ["East", "West", "West", "North"]  # first of each kept, in order
    assert [r[2] for r in data] == [1234.5, 99.0, -12.0, 5.0]
    assert data[1][3] == 20  # the median of 10, 30, 30, 20


def test_a_comma_is_a_decimal_mark_only_when_every_value_says_so(tmp_path):
    path, profile = write(tmp_path, 'Price\n"€1.234,50"\n"€99,00"\n"€5"\n')
    target = tmp_path / "out.parquet"
    clean.apply(path, profile, [{"action": "currency", "field": "Price"}], target)
    assert [r[0] for r in rows(target)] == [1234.5, 99.0, 5.0]


def test_empty_values_can_be_dropped_or_filled_with_a_value(tmp_path):
    path, profile = write(tmp_path, MESSY)
    target = tmp_path / "a.parquet"
    count, changes, _ = clean.apply(path, profile, [{"action": "drop_empty", "field": "Tag"}],
                                    target)  # fmt: skip
    assert count == 3 and changes == ["Dropped 2 rows with no Tag."]
    target = tmp_path / "b.parquet"
    fill = {"action": "fill", "field": "Qty", "method": "value", "value": "7"}
    clean.apply(path, profile, [fill], target)
    assert [r[3] for r in rows(target)] == [10, 7, 30, 30, 20]


@pytest.mark.parametrize(
    ("actions", "words"),
    [
        ([{"action": "explode", "field": "Region"}], "no fix called"),
        ([{"action": "trim", "field": "Nope"}], "no field"),
        ([{"action": "trim", "field": "Qty"}], "isn't text"),
        ([{"action": "fill", "field": "Tag", "method": "median"}], "no median"),
        ([{"action": "fill", "field": "Qty", "method": "value", "value": "lots"}], "isn't a"),
        ([{"action": "trim", "field": "Region"}] * 2, "once per field"),
        ([], "Pick 1 to 20"),
    ],
)
def test_fixes_are_checked(tmp_path, actions, words):
    path, profile = write(tmp_path, MESSY)
    with pytest.raises(Exception) as caught:
        clean.apply(path, profile, actions, tmp_path / "out.parquet")
    assert words in str(caught.value.message)


# ---- Through the routes -------------------------------------------------------------------


async def made_messy(client, as_, platform) -> dict:
    platform.models = []
    files = {"file": ("messy.csv", MESSY.encode(), "text/csv")}
    response = await client.post("/datasets", files=files, headers=as_("ana"))
    assert response.status_code == 201, response.text
    return response.json()["dashboard"]


async def clean_it(client, headers, dash, actions, key="s1"):
    return await client.post(f"/dashboards/{dash['id']}/files/{key}/clean",
                             json={"actions": actions, "base_version": dash["version"]},
                             headers=headers)  # fmt: skip


async def test_the_dashboard_moves_onto_the_cleaned_file_and_undo_moves_it_back(
    client, as_, platform, tmp_path
):
    dash = await made_messy(client, as_, platform)
    url = f"/dashboards/{dash['id']}"
    offered = await client.get(f"{url}/files/s1/clean", headers=as_("ana"))
    assert offered.status_code == 200
    assert ("trim", "Region") in by_action(offered.json()["suggestions"])
    first = rows(next((tmp_path / "storage").rglob("data.parquet")))

    response = await clean_it(client, as_("ana"), dash, [{"action": "trim", "field": "Region"},
                                                          {"action": "dedupe"}])  # fmt: skip
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["key"] == "s2"
    assert body["changes"] == ["Trimmed spaces in 1 value of Region.", "Removed 1 repeated row."]
    cleaned = body["dashboard"]
    assert [s["file_name"] for s in cleaned["sources"]] == ["messy.csv", "messy (cleaned).csv"]
    assert cleaned["sources"][1]["row_count"] == 4
    assert cleaned["version"] == dash["version"] + 1
    assert all(c["source"] == "s2" for c in cleaned["spec"]["charts"])
    data = (await client.get(f"{url}/data", headers=as_("ana"))).json()
    assert data["charts"]  # the charts read the cleaned file

    # The old file is untouched and still on the dashboard: undo goes back to it.
    files = sorted((tmp_path / "storage").rglob("data.parquet"), key=lambda p: p.stat().st_mtime)
    assert len(files) == 2 and rows(files[0]) == first
    undone = (await client.post(f"{url}/undo", headers=as_("ana"))).json()["dashboard"]
    assert all(c["source"] == "s1" for c in undone["spec"]["charts"])
    kept = await client.delete(f"{url}/files/s2", headers=as_("ana"))
    assert kept.status_code == 409  # History can bring the cleaned version back


async def test_cleaning_a_cleaned_file_keeps_one_cleaned_name(client, as_, platform):
    dash = await made_messy(client, as_, platform)
    once = (await clean_it(client, as_("ana"), dash, [{"action": "dedupe"}])).json()["dashboard"]
    twice = await clean_it(client, as_("ana"), once, [{"action": "trim", "field": "Region"}], "s2")
    assert twice.status_code == 201, twice.text
    names = [s["file_name"] for s in twice.json()["dashboard"]["sources"]]
    assert names == ["messy.csv", "messy (cleaned).csv", "messy (cleaned).csv"]


async def test_a_fix_that_changes_nothing_writes_nothing(client, as_, platform, tmp_path):
    dash = await made_messy(client, as_, platform)
    once = (await clean_it(client, as_("ana"), dash, [{"action": "dedupe"}])).json()["dashboard"]
    again = await clean_it(client, as_("ana"), once, [{"action": "dedupe"}], "s2")
    assert again.status_code == 422 and again.json()["error"]["code"] == "nothing_to_clean"
    assert len(list((tmp_path / "storage").rglob("data.parquet"))) == 2


async def test_a_fix_that_breaks_a_chart_is_refused(client, as_, platform, tmp_path):
    dash = await made_messy(client, as_, platform)
    # A chart grouping by Price as text: made a number, it can't group any more.
    chart = {"title": "By price", "type": "bar", "x": {"field": "Price"},
             "y": {"field": "Region", "agg": "count"}}  # fmt: skip
    dash = (await client.post(f"/dashboards/{dash['id']}/ops",
                              json={"ops": [{"op": "add_chart", "chart": chart}],
                                    "base_version": dash["version"]},
                              headers=as_("ana"))).json()["dashboard"]  # fmt: skip
    refused = await clean_it(client, as_("ana"), dash, [{"action": "currency", "field": "Price"}])
    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["code"] == "invalid_edit"
    assert len(list((tmp_path / "storage").rglob("data.parquet"))) == 1


async def test_only_the_owner_cleans_and_other_organizations_see_nothing(client, as_, platform):
    dash = await made_messy(client, as_, platform)
    await client.put(f"/dashboards/{dash['id']}/sharing", json={"org": True, "user_ids": []},
                     headers=as_("ana"))  # fmt: skip
    seen = await client.get(f"/dashboards/{dash['id']}/files/s1/clean", headers=as_("ben"))
    assert seen.status_code == 200  # anyone who can see it sees the fixes
    refused = await clean_it(client, as_("ben"), dash, [{"action": "dedupe"}])
    assert refused.status_code == 403
    other = await client.get(f"/dashboards/{dash['id']}/files/s1/clean",
                             headers=as_("cat", org=ORG_B))  # fmt: skip
    assert other.status_code == 404
    unknown = await client.get(f"/dashboards/{dash['id']}/files/s5/clean", headers=as_("ana"))
    assert unknown.status_code == 404


async def test_a_stale_version_cleans_nothing(client, as_, platform, tmp_path):
    dash = await made_messy(client, as_, platform)
    stale = {**dash, "version": dash["version"] - 1}
    response = await clean_it(client, as_("ana"), stale, [{"action": "dedupe"}])
    assert response.status_code == 409
    assert len(list((tmp_path / "storage").rglob("data.parquet"))) == 1
