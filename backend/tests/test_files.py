"""Several data files on one dashboard, each its own data source (docs/spec.md sections 4, 5.2)."""

from __future__ import annotations

import io
import json
import zipfile

import pytest

from app.tableau_builder import ai, ops, rules
from app.tableau_builder.spec import Spec
from app.tableau_builder.tableau import validate
from tests.conftest import ORG_B
from tests.helpers import SAMPLE_CSV

REGIONS = ["Central", "East", "South", "West"]
TARGETS = "Region,Month,Target\n" + "".join(
    f"{r},2025-{m:02d}-01,{(i + 1) * 100 + m}\n" for i, r in enumerate(REGIONS) for m in (1, 2, 3)
)
TARGET_TOTAL = sum((i + 1) * 100 + m for i in range(4) for m in (1, 2, 3))


async def upload(client, headers, data: bytes, name: str):
    files = {"file": (name, data, "text/csv")}
    return await client.post("/datasets", files=files, headers=headers)


async def add(client, headers, dash: dict, data: bytes = TARGETS.encode(), name="targets.csv"):
    files = {"file": (name, data, "text/csv")}
    form = {"base_version": str(dash["version"])}
    return await client.post(f"/dashboards/{dash['id']}/files", files=files, data=form,
                             headers=headers)  # fmt: skip


@pytest.fixture
async def made(client, as_, platform):
    platform.models = []  # no AI: the rule-based dashboard
    response = await upload(client, as_("ana"), SAMPLE_CSV.read_bytes(), "orders.csv")
    assert response.status_code == 201, response.text
    return response.json()["dashboard"]


@pytest.fixture
async def two(client, as_, made):
    response = await add(client, as_("ana"), made)
    assert response.status_code == 200, response.text
    return response.json()["dashboard"]


async def edit(client, headers, dash, operations):
    return await client.post(f"/dashboards/{dash['id']}/ops",
                             json={"ops": operations, "base_version": dash["version"]},
                             headers=headers)  # fmt: skip


async def test_a_second_file_is_its_own_source_with_its_own_charts(made, two):
    assert [s["key"] for s in two["sources"]] == ["s1", "s2"]
    assert [s["file_name"] for s in two["sources"]] == ["orders.csv", "targets.csv"]
    assert two["dataset"]["file_name"] == "orders.csv"  # the first file, as before
    assert two["version"] == made["version"] + 1 and two["can_undo"]
    added = [c for c in two["spec"]["charts"] if c["source"] == "s2"]
    assert 1 <= len(added) <= 3
    assert len(two["spec"]["charts"]) == len(made["spec"]["charts"]) + len(added)
    assert all(c["source"] == "s1" for c in made["spec"]["charts"])


async def test_each_chart_counts_its_own_file(client, as_, two):
    ops_ = [{"op": "add_chart", "chart": {"source": "s2", "title": "Target", "type": "kpi",
                                         "y": {"field": "Target", "agg": "sum"}}}]  # fmt: skip
    dash = (await edit(client, as_("ana"), two, ops_)).json()["dashboard"]
    kpi = dash["spec"]["charts"][-1]
    data = (await client.get(f"/dashboards/{dash['id']}/data", headers=as_("ana"))).json()
    assert data["charts"][kpi["id"]]["rows"] == [{"y": TARGET_TOTAL}]


async def test_a_dashboard_filter_only_filters_charts_of_its_file(client, as_, two):
    kpis = [
        {"op": "add_chart", "chart": {"source": s, "title": t, "type": "kpi",
                                      "y": {"field": f, "agg": "count"}}}
        for s, t, f in (("s1", "Orders", "Order ID"), ("s2", "Targets", "Target"))
    ]  # fmt: skip
    dash = (await edit(client, as_("ana"), two, kpis)).json()["dashboard"]
    west = [
        {
            "op": "add_filter",
            "scope": "dashboard",
            "filter": {"source": "s2", "field": "Region", "op": "in", "values": ["West"]},
        }
    ]
    dash = (await edit(client, as_("ana"), dash, west)).json()["dashboard"]
    orders, targets = dash["spec"]["charts"][-2:]
    data = (await client.get(f"/dashboards/{dash['id']}/data", headers=as_("ana"))).json()
    assert data["charts"][targets["id"]]["rows"] == [{"y": 3}]  # West's 3 months
    assert data["charts"][orders["id"]]["rows"] == [{"y": 600}]  # the orders aren't filtered


async def test_fields_are_checked_against_the_charts_own_file(client, as_, two):
    wrong = [{"op": "add_chart", "chart": {"source": "s2", "title": "Sales", "type": "kpi",
                                          "y": {"field": "Sales", "agg": "sum"}}}]  # fmt: skip
    response = await edit(client, as_("ana"), two, wrong)
    assert response.status_code == 422
    assert "'Sales' is not a column" in response.json()["error"]["message"]
    nowhere = [{"op": "set_source", "chart_id": "c1", "source": "s5"}]
    response = await edit(client, as_("ana"), two, nowhere)
    assert response.status_code == 422 and "no data source 's5'" in response.text
    # c1 sums Sales: moving it to the targets file needs its fields there too.
    moved = await edit(client, as_("ana"), two, [{"op": "set_source", "chart_id": "c1",
                                                   "source": "s2"}])  # fmt: skip
    assert moved.status_code == 422


async def test_the_twbx_has_one_data_source_per_file(client, as_, two):
    response = await client.post(f"/dashboards/{two['id']}/export", headers=as_("ana"))
    assert response.status_code == 200, response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as z:
        names = z.namelist()
        assert "Data/Extracts/orders.hyper" in names and "Data/Extracts/targets.hyper" in names
        twb_name = next(n for n in names if n.endswith(".twb"))
        xml = z.read(twb_name)
    assert validate.problems(xml) == []
    from lxml import etree

    root = etree.fromstring(xml)
    sources = root.findall("datasources/datasource")
    assert [d.get("caption") for d in sources] == ["orders", "targets"]
    # Each sheet names the data source of its chart.
    by_name = {d.get("caption"): d.get("name") for d in sources}
    used = {w.find("table/view/datasource-dependencies").get("datasource")
            for w in root.iterfind("worksheets/worksheet")}  # fmt: skip
    assert used == set(by_name.values())
    assert b'dbname="Data/Extracts/targets.hyper"' in xml


def test_two_files_with_the_same_name_get_two_extracts(tmp_path):
    from app.tableau_builder import ingest
    from app.tableau_builder.profile import profile_parquet
    from app.tableau_builder.tableau import build

    files = []
    for key, folder in (("s1", "a"), ("s2", "b")):
        (tmp_path / folder).mkdir()
        parquet = tmp_path / folder / "data.parquet"
        ingest.to_parquet(SAMPLE_CSV.read_bytes(), "orders.csv", parquet)
        files.append(build.DataFile(key, profile_parquet(parquet), parquet, "orders.csv"))
    spec = rules.build(files[0].profile, "ds", "orders.csv")
    spec.charts[1].source = "s2"
    out = build.build_twbx(spec, files, target=tmp_path / "o.twbx")
    with zipfile.ZipFile(out) as z:
        assert sorted(n for n in z.namelist() if n.endswith(".hyper")) == [
            "Data/Extracts/orders (2).hyper", "Data/Extracts/orders.hyper",
        ]  # fmt: skip


async def test_a_file_in_use_stays_and_the_first_file_always_stays(client, as_, two):
    url = f"/dashboards/{two['id']}/files"
    used = await client.delete(f"{url}/s2", headers=as_("ana"))
    assert used.status_code == 409 and used.json()["error"]["code"] == "file_in_use"
    first = await client.delete(f"{url}/s1", headers=as_("ana"))
    assert first.status_code == 422 and first.json()["error"]["code"] == "first_file"
    unknown = await client.delete(f"{url}/s4", headers=as_("ana"))
    assert unknown.status_code == 404
    # Undone, the charts are gone from the current version, but History can bring them back.
    await client.post(f"/dashboards/{two['id']}/undo", headers=as_("ana"))
    kept = await client.delete(f"{url}/s2", headers=as_("ana"))
    assert kept.status_code == 409 and "earlier version" in kept.json()["error"]["message"]


async def test_an_unused_file_can_be_removed(client, as_, platform, tmp_path):
    platform.models = []
    full = (await upload(client, as_("ana"), SAMPLE_CSV.read_bytes(), "orders.csv")).json()
    dash = full["dashboard"]
    # Fill the dashboard, so the added file gets no charts of its own.
    room = 12 - len(dash["spec"]["charts"])
    more = [{"op": "add_chart", "chart": {"title": f"K{i}", "type": "kpi",
                                          "y": {"field": "Sales", "agg": "sum"}}}
            for i in range(room)]  # fmt: skip
    dash = (await edit(client, as_("ana"), dash, more)).json()["dashboard"]
    dash = (await add(client, as_("ana"), dash)).json()["dashboard"]
    assert [s["key"] for s in dash["sources"]] == ["s1", "s2"]
    assert all(c["source"] == "s1" for c in dash["spec"]["charts"])
    folders = sorted(p.name for p in (tmp_path / "storage").rglob("data.parquet"))
    assert len(folders) == 2
    removed = await client.delete(f"/dashboards/{dash['id']}/files/s2", headers=as_("ana"))
    assert removed.status_code == 200, removed.text
    assert [s["key"] for s in removed.json()["dashboard"]["sources"]] == ["s1"]
    assert len(list((tmp_path / "storage").rglob("data.parquet"))) == 1


async def test_only_the_owner_adds_files(client, as_, made):
    other = await add(client, as_("bea"), made)
    assert other.status_code == 404  # not shared with Bea: she can't see it
    elsewhere = await add(client, as_("ana", org=ORG_B), made)
    assert elsewhere.status_code == 404
    await client.put(f"/dashboards/{made['id']}/sharing", json={"org": True, "user_ids": []},
                     headers=as_("ana"))  # fmt: skip
    shared = await add(client, as_("bea"), made)
    assert shared.status_code == 403 and shared.json()["error"]["code"] == "read_only"


async def test_a_stale_version_or_a_bad_file_adds_nothing(client, as_, made):
    stale = await client.post(
        f"/dashboards/{made['id']}/files", files={"file": ("t.csv", TARGETS.encode())},
        data={"base_version": "7"}, headers=as_("ana"),
    )  # fmt: skip
    assert stale.status_code == 409
    wrong = await add(client, as_("ana"), made, b"%PDF-1.4", name="report.pdf")
    assert wrong.status_code == 415
    dash = (await client.get(f"/dashboards/{made['id']}", headers=as_("ana"))).json()["dashboard"]
    assert [s["key"] for s in dash["sources"]] == ["s1"] and dash["version"] == 1


async def test_at_most_eight_files(client, as_, made):
    dash = made
    for n in range(7):
        response = await add(client, as_("ana"), dash, name=f"t{n}.csv")
        assert response.status_code == 200, response.text
        dash = response.json()["dashboard"]
    assert len(dash["sources"]) == 8
    ninth = await add(client, as_("ana"), dash, name="t9.csv")
    assert ninth.status_code == 422 and ninth.json()["error"]["code"] == "too_many_files"


async def test_a_copy_has_its_own_copy_of_every_file(client, as_, two, tmp_path):
    await client.put(f"/dashboards/{two['id']}/sharing", json={"org": True, "user_ids": []},
                     headers=as_("ana"))  # fmt: skip
    copy = (await client.post(f"/dashboards/{two['id']}/copy", headers=as_("bea"))).json()
    copied = copy["dashboard"]
    assert [s["file_name"] for s in copied["sources"]] == ["orders.csv", "targets.csv"]
    assert {s["id"] for s in copied["sources"]}.isdisjoint({s["id"] for s in two["sources"]})
    await client.delete(f"/dashboards/{two['id']}", headers=as_("ana"))
    data = await client.get(f"/dashboards/{copied['id']}/data", headers=as_("bea"))
    assert data.status_code == 200
    assert len(list((tmp_path / "storage").rglob("data.parquet"))) == 2  # the copy's two


async def test_deleting_the_dashboard_deletes_its_files(client, as_, two, tmp_path):
    assert len(list((tmp_path / "storage").rglob("data.parquet"))) == 2
    gone = await client.delete(f"/dashboards/{two['id']}", headers=as_("ana"))
    assert gone.status_code == 204
    assert list((tmp_path / "storage").rglob("data.parquet")) == []


def test_old_specs_read_as_using_the_first_file():
    spec = Spec.model_validate({"title": "Old", "dataset_id": "d",
                                "filters": [{"field": "Region", "op": "in", "values": ["West"]}],
                                "charts": [{"title": "Sales", "type": "kpi",
                                            "y": {"field": "Sales", "agg": "sum"}}]})  # fmt: skip
    assert spec.charts[0].source == "s1" and spec.filters[0].source == "s1"


def test_the_ai_sees_every_file_by_key(tmp_path):
    from tests.helpers import sample_parquet

    _, profile = sample_parquet(tmp_path)
    spec = rules.build(profile, "d", "orders.csv")
    one = json.loads(ai.edit_text(spec, profile, "hi", None))
    assert "profile" in one and "sources" not in one
    target = {"name": "Target", "type": "number", "role": "measure", "nulls": 0, "distinct": 2,
              "min": 1, "max": 2}  # fmt: skip
    other = {"row_count": 2, "columns": [target]}
    both = json.loads(ai.edit_text(spec, {"s1": profile, "s2": other}, "hi", None,
                                   {"s1": "orders.csv", "s2": "targets.csv"}))  # fmt: skip
    assert [(s["key"], s["file"]) for s in both["sources"]] == [
        ("s1", "orders.csv"), ("s2", "targets.csv"),
    ]  # fmt: skip
    step = ai.edit_step(spec, {"s1": profile, "s2": other})
    answer, problems = step.check(
        {"reply": "Added the target.", "ops": [{"op": "add_chart", "chart": {
            "source": "s2", "title": "Target", "type": "kpi",
            "y": {"field": "Target", "agg": "sum"}}}]},
        "",
    )  # fmt: skip
    assert problems == [] and answer.spec.charts[-1].source == "s2"
    _, problems = step.check(
        {"reply": "x", "ops": [{"op": "add_chart", "chart": {
            "source": "s2", "title": "S", "type": "kpi", "y": {"field": "Sales", "agg": "sum"}}}]},
        "",
    )  # fmt: skip
    assert problems and "'Sales' is not a column" in problems[0]


def test_ops_take_one_profile_or_profiles_by_source(tmp_path):
    from tests.helpers import sample_parquet

    _, profile = sample_parquet(tmp_path)
    spec = rules.build(profile, "d", "orders.csv")
    title = [ops.SetTitle(op="set_title", chart_id=None, title="Same")]
    assert ops.apply(spec, title, profile)[0] == ops.apply(spec, title, {"s1": profile})[0]


async def test_leaving_or_closing_deletes_the_added_files_too(client, as_, signer, db, two):
    from sqlalchemy import select

    from app.tableau_builder.models import Dashboard, DashboardFile, Dataset
    from tests.conftest import ORG_A, PEOPLE
    from tests.test_platform import _send_event

    await client.put(f"/dashboards/{two['id']}/sharing", json={"org": True, "user_ids": []},
                     headers=as_("ana"))  # fmt: skip
    copy = (await client.post(f"/dashboards/{two['id']}/copy", headers=as_("bea"))).json()
    assert (await _send_event(client, signer, "user.deleted", PEOPLE["ana"])).status_code == 200
    async with db() as session:
        ids = [str(i) for i in (await session.scalars(select(Dashboard.id))).all()]
        assert ids == [copy["dashboard"]["id"]]
        assert len((await session.scalars(select(DashboardFile))).all()) == 1  # Bea's copy's
        assert len((await session.scalars(select(Dataset))).all()) == 2
    data = await client.get(f"/dashboards/{copy['dashboard']['id']}/data", headers=as_("bea"))
    assert data.status_code == 200
    assert (await _send_event(client, signer, "organization.deleted", ORG_A)).status_code == 200
    async with db() as session:
        assert (await session.scalars(select(DashboardFile))).all() == []


async def test_a_compressed_upload_reads_like_the_plain_file(client, as_, platform, made):
    """The screen gzips text files so they fit through DataMondo; the backend unpacks them."""
    import gzip

    plain = SAMPLE_CSV.read_bytes()
    files = {"file": ("orders.csv", gzip.compress(plain), "text/csv")}
    up = await client.post("/datasets", files=files, data={"encoding": "gzip"},
                           headers=as_("ana"))  # fmt: skip
    assert up.status_code == 201, up.text
    assert up.json()["dashboard"]["dataset"]["row_count"] == made["dataset"]["row_count"]
    added = await client.post(
        f"/dashboards/{made['id']}/files",
        files={"file": ("targets.csv", gzip.compress(TARGETS.encode()), "text/csv")},
        data={"base_version": str(made["version"]), "encoding": "gzip"}, headers=as_("ana"),
    )  # fmt: skip
    assert added.status_code == 200, added.text
    assert added.json()["dashboard"]["sources"][1]["row_count"] == 12


async def test_a_compressed_upload_cannot_unpack_past_the_limit(client, as_, made):
    import gzip

    limit = client.app.state.settings.max_upload_bytes
    bomb = gzip.compress(b"a," * (limit // 2 + 10))
    files = {"file": ("big.csv", bomb, "text/csv")}
    response = await client.post("/datasets", files=files, data={"encoding": "gzip"},
                                 headers=as_("ana"))  # fmt: skip
    assert response.status_code == 413 and response.json()["error"]["code"] == "file_too_large"
    broken = await client.post("/datasets", files={"file": ("x.csv", b"not gzip", "text/csv")},
                               data={"encoding": "gzip"}, headers=as_("ana"))  # fmt: skip
    assert broken.status_code == 422 and broken.json()["error"]["code"] == "file_unreadable"
    other = await client.post("/datasets", files={"file": ("x.csv", b"a\n1", "text/csv")},
                              data={"encoding": "br"}, headers=as_("ana"))  # fmt: skip
    assert other.status_code == 422


async def send_in_pieces(client, headers, data: bytes, size: int = 512 * 1024) -> str:
    start = await client.post("/uploads", headers=headers)
    assert start.status_code == 201, start.text
    upload_id = start.json()["upload_id"]
    for index in range(0, max(1, -(-len(data) // size))):
        piece = data[index * size : (index + 1) * size]
        r = await client.post(f"/uploads/{upload_id}/pieces", data={"index": str(index)},
                              files={"piece": ("blob", piece)}, headers=headers)  # fmt: skip
        assert r.status_code == 200, r.text
    return upload_id


async def test_a_file_sent_in_pieces_reads_like_one_sent_whole(client, as_, platform, made):
    """DataMondo refuses big requests, so the screen sends large files in pieces."""
    from tests.helpers import excel_bytes

    platform.models = []
    rows = [["Region", "Sales"]] + [[f"R{i % 7}", i] for i in range(40000)]
    book = excel_bytes({"Empty": [["x"]], "Sales": rows})
    assert len(book) > 4 * 100 * 1024  # really several pieces
    upload_id = await send_in_pieces(client, as_("ana"), book, size=100 * 1024)
    made2 = await client.post("/datasets", data={"upload_id": upload_id, "file_name": "big.xlsx",
                                                 "sheet": "Sales"}, headers=as_("ana"))  # fmt: skip
    assert made2.status_code == 201, made2.text
    dataset = made2.json()["dashboard"]["dataset"]
    assert dataset["row_count"] == 40000 and dataset["sheet"] == "Sales"
    # Used once: the pieces are gone.
    again = await client.post("/datasets", data={"upload_id": upload_id, "file_name": "big.xlsx"},
                              headers=as_("ana"))  # fmt: skip
    assert again.status_code == 404 and again.json()["error"]["code"] == "upload_not_found"
    # And as an added file, compressed text in pieces.
    import gzip

    upload_id = await send_in_pieces(client, as_("ana"), gzip.compress(TARGETS.encode()), size=40)
    added = await client.post(
        f"/dashboards/{made['id']}/files",
        data={"upload_id": upload_id, "file_name": "targets.csv", "encoding": "gzip",
              "base_version": str(made["version"])}, headers=as_("ana"),
    )  # fmt: skip
    assert added.status_code == 200, added.text
    assert added.json()["dashboard"]["sources"][1]["row_count"] == 12


async def test_pieces_belong_to_whoever_started_the_upload(client, as_):
    upload_id = await send_in_pieces(client, as_("ana"), b"a,b\n1,2\n")
    for other in (as_("bea"), as_("ana", org=ORG_B)):
        piece = await client.post(f"/uploads/{upload_id}/pieces", data={"index": "1"},
                                  files={"piece": ("blob", b"x")}, headers=other)  # fmt: skip
        assert piece.status_code == 404
        used = await client.post("/datasets", data={"upload_id": upload_id, "file_name": "a.csv"},
                                 headers=other)  # fmt: skip
        assert used.status_code == 404
    mine = await client.post("/datasets", data={"upload_id": upload_id, "file_name": "a.csv"},
                             headers=as_("ana"))  # fmt: skip
    assert mine.status_code == 201, mine.text


async def test_pieces_are_checked(client, as_):
    upload_id = (await client.post("/uploads", headers=as_("ana"))).json()["upload_id"]
    url = f"/uploads/{upload_id}/pieces"
    too_big = b"x" * (1024 * 1024 + 1)
    big = await client.post(url, data={"index": "0"}, files={"piece": ("b", too_big)},
                            headers=as_("ana"))  # fmt: skip
    assert big.status_code == 413
    bad = await client.post(url, data={"index": "-1"}, files={"piece": ("b", b"x")},
                            headers=as_("ana"))  # fmt: skip
    assert bad.status_code == 422
    await client.post(
        url, data={"index": "0"}, files={"piece": ("b", b"a,b\n")}, headers=as_("ana")
    )
    await client.post(
        url, data={"index": "2"}, files={"piece": ("b", b"1,2\n")}, headers=as_("ana")
    )
    gap = await client.post("/datasets", data={"upload_id": upload_id, "file_name": "a.csv"},
                            headers=as_("ana"))  # fmt: skip
    assert gap.status_code == 422 and gap.json()["error"]["code"] == "upload_incomplete"
    pdf = await client.post("/datasets", data={"upload_id": upload_id, "file_name": "a.pdf"},
                            headers=as_("ana"))  # fmt: skip
    assert pdf.status_code == 415
    nothing = await client.post("/datasets", data={}, headers=as_("ana"))
    assert nothing.status_code == 422


async def test_pieces_cannot_add_up_past_the_limit(client, as_):
    client.app.state.settings.max_upload_bytes = 2 * 1024 * 1024
    upload_id = (await client.post("/uploads", headers=as_("ana"))).json()["upload_id"]
    url = f"/uploads/{upload_id}/pieces"
    piece = b"x" * (1024 * 1024)
    for i in (0, 1):
        r = await client.post(url, data={"index": str(i)}, files={"piece": ("b", piece)},
                              headers=as_("ana"))  # fmt: skip
        assert r.status_code == 200
    over = await client.post(url, data={"index": "2"}, files={"piece": ("b", b"x")},
                             headers=as_("ana"))  # fmt: skip
    assert over.status_code == 413 and over.json()["error"]["code"] == "file_too_large"


async def test_a_person_leaving_takes_their_unfinished_uploads(client, as_, signer, tmp_path):
    from tests.conftest import PEOPLE
    from tests.test_platform import _send_event

    await send_in_pieces(client, as_("ana"), b"a,b\n1,2\n")
    assert list((tmp_path / "storage").rglob("*.part"))
    assert (await _send_event(client, signer, "user.deleted", PEOPLE["ana"])).status_code == 200
    assert list((tmp_path / "storage").rglob("*.part")) == []


# ---- Saved relationships (docs/spec.md section 4.6) ----------------------------------------

GOALS = "Region,Goal\nCentral,1\nEast,2\nNorth,3\n"


@pytest.fixture
async def with_goals(client, as_, made):
    response = await add(client, as_("ana"), made, GOALS.encode(), "goals.csv")
    assert response.status_code == 200, response.text
    return response.json()["dashboard"]


async def test_a_relationship_check_counts_unmatched_rows_on_both_sides(client, as_, with_goals):
    import pandas as pd

    orders = pd.read_csv(SAMPLE_CSV)
    body = {"main": "s1", "other": "s2", "on": [["Region", "Region"]]}
    response = await client.post(f"/dashboards/{with_goals['id']}/relationships/check",
                                 json=body, headers=as_("ana"))  # fmt: skip
    assert response.status_code == 200, response.text
    got = response.json()
    unmatched = int((~orders["Region"].isin(["Central", "East"])).sum())
    assert got["main_rows"] == len(orders) and got["other_rows"] == 3
    assert got["main_unmatched"] == unmatched and got["other_unmatched"] == 1  # North
    assert got["main_side"] == "many" and got["other_side"] == "1"
    assert got["warnings"] == [
        f"{unmatched:,} rows of orders.csv have no match in goals.csv.",
        "1 row of goals.csv has no match in orders.csv.",
    ]


async def test_many_to_many_keys_are_warned_about(client, as_, two):
    body = {"main": "s1", "other": "s2", "on": [["Region", "Region"]]}
    got = (await client.post(f"/dashboards/{two['id']}/relationships/check", json=body,
                             headers=as_("ana"))).json()  # fmt: skip
    assert got["main_side"] == "many" and got["other_side"] == "many"
    assert any("many to many" in w for w in got["warnings"])


async def test_relationship_checks_are_scoped(client, as_, with_goals):
    url = f"/dashboards/{with_goals['id']}/relationships/check"
    body = {"main": "s1", "other": "s2", "on": [["Region", "Region"]]}
    other_org = await client.post(url, json=body, headers=as_("cat", org=ORG_B))
    assert other_org.status_code == 404
    same = await client.post(url, json={**body, "other": "s1"}, headers=as_("ana"))
    assert same.status_code == 422
    bad = await client.post(url, json={**body, "on": [["Nope", "Region"]]}, headers=as_("ana"))
    assert bad.status_code == 422 and "no field" in bad.json()["error"]["message"]


async def test_relationships_are_saved_in_the_spec_and_keep_their_files(client, as_, with_goals):
    rel = {"main": "s1", "other": "s2", "on": [["Region", "Region"]]}
    saved = await edit(client, as_("ana"), with_goals,
                       [{"op": "add_relationship", "relationship": rel}])  # fmt: skip
    assert saved.status_code == 200, saved.text
    dash = saved.json()["dashboard"]
    assert dash["spec"]["relationships"] == [{"id": "r1", **rel}]
    # The same pair again, either way round, is refused.
    mirror = {"main": "s2", "other": "s1", "on": [["Region", "Region"]]}
    again = await edit(client, as_("ana"), dash,
                       [{"op": "add_relationship", "relationship": mirror}])  # fmt: skip
    assert again.status_code == 422 and "already related" in again.text
    for wrong in (
        {"main": "s1", "other": "s1", "on": [["Region", "Region"]]},
        {"main": "s1", "other": "s2", "on": [["Region", "Goal Typo"]]},
        {"main": "s1", "other": "s7", "on": [["Region", "Region"]]},
    ):
        refused = await edit(client, as_("ana"), dash,
                             [{"op": "add_relationship", "relationship": wrong}])  # fmt: skip
        assert refused.status_code == 422, wrong
    # A file a relationship uses stays, like one a chart uses.
    gone = [{"op": "remove_chart", "chart_id": c["id"]}
            for c in dash["spec"]["charts"] if c["source"] == "s2"]  # fmt: skip
    dash = (await edit(client, as_("ana"), dash, gone)).json()["dashboard"]
    kept = await client.delete(f"/dashboards/{dash['id']}/files/s2", headers=as_("ana"))
    assert kept.status_code == 409
    removed = await edit(client, as_("ana"), dash, [{"op": "remove_relationship", "id": "r1"}])
    assert removed.json()["dashboard"]["spec"]["relationships"] == []
    missing = await edit(client, as_("ana"), removed.json()["dashboard"],
                         [{"op": "remove_relationship", "id": "r1"}])  # fmt: skip
    assert missing.status_code == 422


def test_cleaning_moves_relationships_with_the_file():
    from app.tableau_builder.prep import moved_to

    spec = Spec.model_validate({
        "title": "T", "dataset_id": "d", "charts": [],
        "relationships": [{"id": "r1", "main": "s1", "other": "s2", "on": [["A", "B"]]}],
    })  # fmt: skip
    moved = moved_to(spec, "s2", "s3")
    assert (moved.relationships[0].main, moved.relationships[0].other) == ("s1", "s3")
    assert spec.relationships[0].other == "s2"  # the old version is untouched
