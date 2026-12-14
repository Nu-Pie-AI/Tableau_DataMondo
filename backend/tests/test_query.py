"""Every number comes from DuckDB (docs/spec.md section 5.3). Checked against pandas."""

from __future__ import annotations

import pytest

from app.tableau_builder import ops, query, rules
from tests.helpers import sample_frame, sample_parquet


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    return sample_parquet(tmp_path_factory.mktemp("q"))


def chart_data(spec, sample):
    path, profile = sample
    return query.dashboard_data(spec, profile, path)


def edit(spec, profile, *raw):
    parsed, problems = ops.parse_ops(list(raw))
    new, problems = ops.apply(spec, parsed, profile)
    assert problems == [], problems
    return new


def test_kpis_and_bars_match_pandas(sample):
    path, profile = sample
    spec = rules.build(profile, "ds", "s.csv")
    data = chart_data(spec, sample)
    frame = sample_frame()
    assert data["c1"]["rows"][0]["y"] == pytest.approx(frame["Sales"].sum())
    by_region = frame.groupby("Region")["Sales"].sum()
    rows = data["c5"]["rows"]
    assert {r["x"]: r["y"] for r in rows} == pytest.approx(by_region.to_dict())
    assert [r["y"] for r in rows] == sorted((r["y"] for r in rows), reverse=True)


def test_monthly_line_truncates_dates(sample):
    path, profile = sample
    spec = rules.build(profile, "ds", "s.csv")
    rows = chart_data(spec, sample)["c4"]["rows"]
    frame = sample_frame()
    monthly = frame.groupby(frame["Order Date"].dt.to_period("M"))["Sales"].sum()
    assert len(rows) == len(monthly)
    assert rows[0]["x"] == "2023-01-01"
    assert rows[0]["y"] == pytest.approx(monthly.iloc[0])


def test_weeks_start_on_monday(sample):
    path, profile = sample
    spec = edit(rules.build(profile, "ds", "s.csv"), profile,
        {"op": "set_field", "chart_id": "c4", "axis": "x", "field": "Order Date",
         "date_part": "week"})  # fmt: skip
    import datetime as dt

    for row in chart_data(spec, sample)["c4"]["rows"]:
        assert dt.date.fromisoformat(row["x"]).weekday() == 0


def test_filters_and_aggregations(sample):
    path, profile = sample
    spec = edit(
        rules.build(profile, "ds", "s.csv"), profile,
        {"op": "add_filter", "scope": "dashboard",
         "filter": {"field": "Region", "op": "in", "values": ["West", "East"]}},
        {"op": "add_filter", "scope": "c2",
         "filter": {"field": "Sales", "op": "between", "min": 100, "max": 500}},
        {"op": "set_field", "chart_id": "c3", "axis": "y", "field": "Order ID", "agg": "countd"},
    )  # fmt: skip
    data = chart_data(spec, sample)
    frame = sample_frame()
    frame = frame[frame["Region"].isin(["West", "East"])]
    assert data["c1"]["rows"][0]["y"] == pytest.approx(frame["Sales"].sum())
    narrow = frame[(frame["Sales"] >= 100) & (frame["Sales"] <= 500)]
    assert data["c2"]["rows"][0]["y"] == pytest.approx(narrow["Profit"].sum())
    assert data["c3"]["rows"][0]["y"] == frame["Order ID"].nunique()


def test_number_filter_given_as_text(sample):
    spec = edit(
        rules.build(sample[1], "ds", "s.csv"), sample[1],
        {"op": "add_filter", "scope": "dashboard",
         "filter": {"field": "Quantity", "op": "in", "values": ["2", 3]}},
    )  # fmt: skip
    frame = sample_frame()
    frame = frame[frame["Quantity"].isin([2, 3])]
    assert chart_data(spec, sample)["c1"]["rows"][0]["y"] == pytest.approx(frame["Sales"].sum())


def test_last_n_counts_back_from_the_latest_date(sample):
    path, profile = sample
    spec = edit(
        rules.build(profile, "ds", "s.csv"), profile,
        {"op": "add_filter", "scope": "c4",
         "filter": {"field": "Order Date", "op": "last_n", "n": 3, "unit": "month"}},
    )  # fmt: skip
    rows = chart_data(spec, sample)["c4"]["rows"]
    # The latest order is 2025-12-29: three months back is 2025-09-30 to 2025-12-29.
    assert [r["x"] for r in rows] == ["2025-10-01", "2025-11-01", "2025-12-01"]


def test_stacked_colors(sample):
    path, profile = sample
    spec = edit(
        rules.build(profile, "ds", "s.csv"), profile,
        {"op": "set_chart_type", "chart_id": "c5", "type": "bar_stacked"},
        {"op": "set_color", "chart_id": "c5", "field": "Category"},
    )  # fmt: skip
    data = chart_data(spec, sample)
    assert len(data["c5"]["rows"]) == 12
    assert {"x", "y", "color"} <= set(data["c5"]["rows"][0])


def test_null_groups_are_kept(tmp_path):
    from app.tableau_builder import ingest
    from app.tableau_builder.profile import profile_parquet

    target = tmp_path / "d.parquet"
    ingest.to_parquet(b"Team,Points\nRed,1\n,2\nBlue,3\n,4\n", "t.csv", target)
    profile = profile_parquet(target)
    spec = rules.build(profile, "ds", "t.csv")
    rows = query.dashboard_data(spec, profile, target)["c2"]["rows"]
    assert {r["x"]: r["y"] for r in rows} == {"Red": 1, "Blue": 3, None: 6}


def test_large_results_are_truncated(sample, monkeypatch):
    path, profile = sample
    monkeypatch.setattr(query, "MAX_ROWS", 5)
    spec = edit(
        rules.build(profile, "ds", "s.csv"), profile,
        {"op": "set_chart_type", "chart_id": "c4", "type": "scatter"},
        {"op": "set_field", "chart_id": "c4", "axis": "x", "field": "Profit"},
    )  # fmt: skip
    result = chart_data(spec, sample)["c4"]
    assert result["truncated"] is True and len(result["rows"]) == 5
    assert max(r["y"] for r in result["rows"]) == pytest.approx(sample_frame()["Sales"].max())
