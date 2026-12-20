"""Typed shapes of the Metrics Explorer `structuredContent`.

The View reads these objects; contract tests validate every tool result against
them. `extra="forbid"` keeps the documented shape honest.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Option(_Model):
    id: str
    label: str


class MetricOption(Option):
    unit: Literal["currency", "count"]


class DatasetOption(Option):
    metrics: list[MetricOption]
    channels: list[str]


class Filters(_Model):
    """The normalized query. Empty `regions`/`channels` never happen: they are expanded to all values."""

    dataset: str
    group_by: str
    metric: str
    regions: list[str]
    channels: list[str]
    date_from: str = Field(description="Inclusive start date, YYYY-MM-DD.")
    date_to: str = Field(description="Inclusive end date, YYYY-MM-DD.")


class GroupRow(_Model):
    key: str
    label: str
    value: float
    share: float = Field(ge=0.0, le=1.0, description="Fraction of the total, 0..1.")
    records: int = Field(ge=0)


class Totals(_Model):
    total: float
    daily_average: float
    days: int = Field(ge=1)
    records: int = Field(ge=0)
    groups: int = Field(ge=0)
    top_key: str | None
    top_label: str | None
    top_share: float = Field(ge=0.0, le=1.0)


class ExplorerOptions(_Model):
    """Choices the View offers. `metrics` and `channels` are those of the current dataset."""

    datasets: list[DatasetOption]
    group_by: list[Option]
    metrics: list[MetricOption]
    regions: list[str]
    channels: list[str]
    date_min: str
    date_max: str


class ExplorerState(_Model):
    """Result of `open_metrics_explorer` and `query_metrics`."""

    kind: Literal["explorer_state"] = "explorer_state"
    filters: Filters
    dataset_label: str
    group_by_label: str
    metric_label: str
    unit: Literal["currency", "count"]
    rows: list[GroupRow]
    totals: Totals
    options: ExplorerOptions


class SeriesPoint(_Model):
    date: str
    value: float


class MetricDetail(_Model):
    """Result of `get_metric_detail`: the daily series of one group."""

    kind: Literal["metric_detail"] = "metric_detail"
    filters: Filters
    key: str
    label: str
    metric_label: str
    unit: Literal["currency", "count"]
    points: list[SeriesPoint]
    total: float
    average: float
    min: float
    max: float
    peak_date: str | None
