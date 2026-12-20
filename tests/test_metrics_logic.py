"""Unit tests for the Metrics Explorer data and query logic (AC6 and friends)."""

from __future__ import annotations

from typing import Any

import pytest
from mcp.server.mcpserver import MCPServer

from mcp_appkit.apps.metrics_explorer import data, logic
from mcp_appkit.apps.metrics_explorer.models import Filters
from tests.helpers import connect


def filters(**overrides: Any) -> Filters:
    args: dict[str, Any] = {"dataset": "sales", "group_by": "region", "metric": "revenue"}
    args.update(overrides)
    return logic.build_filters(**args)


def test_dataset_shape() -> None:
    for dataset_id, spec in data.DATASETS.items():
        rows = data.records(dataset_id)
        assert len(rows) == data.DAYS * len(data.REGIONS) * len(spec.channels) == 4380
        assert rows[0].day == data.START_DATE
        assert rows[-1].day == data.END_DATE
        assert {r.region for r in rows} == set(data.REGIONS)
        assert {r.channel for r in rows} == set(spec.channels)
        for metric in spec.metrics:
            assert all(r.value(metric.id) >= 0 for r in rows)


def test_generation_is_deterministic() -> None:
    first = data.records("sales")
    data.records.cache_clear()
    second = data.records("sales")
    assert first == second
    assert first is not second


@pytest.mark.parametrize("group_by", ["region", "channel", "month", "weekday"])
def test_ac6_query_is_deterministic(group_by: str) -> None:
    query = filters(group_by=group_by, regions=["North", "West"], date_from="2025-02-01", date_to="2025-08-15")
    first = logic.query(query).model_dump()
    data.records.cache_clear()
    second = logic.query(query).model_dump()
    assert first == second


@pytest.mark.anyio
async def test_ac6_tool_is_deterministic_across_calls(metrics_server: MCPServer) -> None:
    args = {"dataset": "support", "group_by": "month", "metric": "escalations", "channels": ["Chat"]}
    async with connect(metrics_server) as client:
        first = await client.call_tool("query_metrics", args)
        second = await client.call_tool("query_metrics", args)
    assert first.structured_content == second.structured_content
    assert first.content == second.content


def test_totals_match_rows_and_raw_records() -> None:
    state = logic.query(filters())
    raw = sum(r.value("revenue") for r in data.records("sales"))
    assert state.totals.total == pytest.approx(raw, abs=0.01)
    assert sum(row.value for row in state.rows) == pytest.approx(state.totals.total, abs=0.05)
    assert sum(row.share for row in state.rows) == pytest.approx(1.0, abs=0.001)
    assert state.totals.records == 4380
    assert state.totals.days == 365
    assert state.totals.daily_average == pytest.approx(state.totals.total / 365, abs=0.01)
    assert state.totals.groups == 4
    # Categorical groups are sorted by value, descending.
    assert [row.value for row in state.rows] == sorted((row.value for row in state.rows), reverse=True)
    assert state.totals.top_key == state.rows[0].key


def test_month_and_weekday_groups_keep_natural_order() -> None:
    months = logic.query(filters(group_by="month"))
    assert [row.key for row in months.rows] == [f"2025-{m:02d}" for m in range(1, 13)]
    assert months.rows[0].label == "Jan 2025"
    weekdays = logic.query(filters(group_by="weekday"))
    assert [row.key for row in weekdays.rows] == list(data.WEEKDAYS)


def test_filters_restrict_records() -> None:
    state = logic.query(
        filters(regions=["North"], channels=["Online", "Retail"], date_from="2025-03-01", date_to="2025-03-31")
    )
    assert state.totals.records == 31 * 1 * 2
    assert state.totals.days == 31
    assert [row.key for row in state.rows] == ["North"]


def test_normalization_is_case_insensitive_and_defaults_apply() -> None:
    f = logic.build_filters(dataset=" SALES ", group_by="Region", metric=None, regions=["north", "WEST"])
    assert (f.dataset, f.group_by, f.metric) == ("sales", "region", "revenue")
    assert f.regions == ["North", "West"]
    assert f.channels == list(data.DATASETS["sales"].channels)
    assert (f.date_from, f.date_to) == ("2025-01-01", "2025-12-31")
    assert logic.build_filters(dataset="support", group_by="channel").metric == "tickets"
    # An empty list means "all", like omitting the filter.
    assert logic.build_filters(dataset="sales", group_by="region", regions=[]).regions == list(data.REGIONS)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"dataset": 3}, "'dataset' must be one of"),
        ({"regions": "North"}, "must be a list of strings"),
        ({"regions": [None]}, "'region' must be one of"),
        ({"dataset": "x" * 500}, "..."),
    ],
)
def test_invalid_inputs(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(logic.InvalidQuery) as excinfo:
        filters(**overrides)
    assert message in str(excinfo.value)
    assert len(str(excinfo.value)) < 300


def test_detail_series_sums_to_group_value() -> None:
    f = filters(date_from="2025-06-01", date_to="2025-06-30")
    state = logic.query(f)
    north = next(row for row in state.rows if row.key == "North")
    detail = logic.detail(f, "north")
    assert detail.key == "North"
    assert len(detail.points) == 30
    assert detail.points[0].date == "2025-06-01"
    assert detail.total == pytest.approx(north.value, abs=0.05)
    assert detail.max == max(p.value for p in detail.points)
    assert detail.peak_date in {p.date for p in detail.points}


def test_detail_for_month_group() -> None:
    detail = logic.detail(filters(group_by="month"), "2025-02")
    assert detail.label == "Feb 2025"
    assert len(detail.points) == 28


def test_detail_rejects_key_outside_filters() -> None:
    with pytest.raises(logic.InvalidQuery, match="Unknown key 'South'"):
        logic.detail(filters(regions=["North"]), "South")


def test_summaries_are_readable() -> None:
    text = logic.summarize_state(logic.query(filters()))
    assert text.startswith("Sales revenue by region from 2025-01-01 to 2025-12-31: total $")
    assert "Top region:" in text
    detail_text = logic.summarize_detail(logic.detail(filters(), "East"))
    assert detail_text.startswith("East revenue from 2025-01-01 to 2025-12-31: total $")
    assert logic.format_value(1234.5, "count") == "1,234.50"
    assert logic.format_value(1234.0, "count") == "1,234"
