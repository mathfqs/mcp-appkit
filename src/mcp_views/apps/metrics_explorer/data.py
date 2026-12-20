"""Deterministic sample datasets for the Metrics Explorer.

Everything here is generated locally from a fixed seed, so the app needs no
network, no files and no database, and every run returns the same numbers.

Two datasets share the same shape: one record per day, region and channel
(365 days x 4 regions x 3 channels = 4,380 records each).

- `sales`: `revenue` (currency) and `orders` (count).
- `support`: `tickets` (count) and `escalations` (count).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cache
from typing import Literal

SEED = "mcp-appkit/metrics-explorer/v1"
"""Seed for the generator. `random.Random(str)` is stable across runs and platforms.

The string keeps the project's v0.1 name on purpose: changing it would change every sample number.
"""

START_DATE = date(2025, 1, 1)
DAYS = 365
END_DATE = START_DATE + timedelta(days=DAYS - 1)

REGIONS: tuple[str, ...] = ("North", "South", "East", "West")

Unit = Literal["currency", "count"]


@dataclass(frozen=True)
class MetricSpec:
    id: str
    label: str
    unit: Unit


@dataclass(frozen=True)
class DatasetSpec:
    id: str
    label: str
    channels: tuple[str, ...]
    metrics: tuple[MetricSpec, ...]

    @property
    def metric_ids(self) -> tuple[str, ...]:
        return tuple(metric.id for metric in self.metrics)

    def metric(self, metric_id: str) -> MetricSpec:
        for metric in self.metrics:
            if metric.id == metric_id:
                return metric
        raise KeyError(metric_id)


DATASETS: dict[str, DatasetSpec] = {
    "sales": DatasetSpec(
        id="sales",
        label="Sales",
        channels=("Online", "Retail", "Partner"),
        metrics=(MetricSpec("revenue", "Revenue", "currency"), MetricSpec("orders", "Orders", "count")),
    ),
    "support": DatasetSpec(
        id="support",
        label="Support",
        channels=("Email", "Chat", "Phone"),
        metrics=(MetricSpec("tickets", "Tickets", "count"), MetricSpec("escalations", "Escalations", "count")),
    ),
}

GROUP_BY: dict[str, str] = {
    "region": "Region",
    "channel": "Channel",
    "month": "Month",
    "weekday": "Weekday",
}

WEEKDAYS: tuple[str, ...] = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


@dataclass(frozen=True)
class Record:
    day: date
    region: str
    channel: str
    values: tuple[tuple[str, float], ...]

    def value(self, metric_id: str) -> float:
        for key, value in self.values:
            if key == metric_id:
                return value
        raise KeyError(metric_id)


_REGION_WEIGHT = {"North": 1.25, "South": 0.85, "East": 1.0, "West": 1.1}
_SALES_CHANNEL_WEIGHT = {"Online": 1.4, "Retail": 1.0, "Partner": 0.6}
_SUPPORT_CHANNEL_WEIGHT = {"Email": 1.3, "Chat": 1.0, "Phone": 0.55}


def _season(day_index: int) -> float:
    """Yearly seasonality: low in late winter, peak in late autumn."""
    return 1.0 + 0.18 * math.sin(2 * math.pi * (day_index - 120) / DAYS)


def _trend(day_index: int) -> float:
    return 1.0 + 0.25 * day_index / DAYS


@cache
def records(dataset_id: str) -> tuple[Record, ...]:
    """All records of a dataset, in (day, region, channel) order. Cached."""
    spec = DATASETS[dataset_id]
    rng = random.Random(f"{SEED}:{dataset_id}")
    rows: list[Record] = []
    for day_index in range(DAYS):
        day = START_DATE + timedelta(days=day_index)
        weekend = day.weekday() >= 5
        base = _season(day_index) * _trend(day_index)
        for region in REGIONS:
            for channel in spec.channels:
                if dataset_id == "sales":
                    weekday_factor = 0.75 if weekend and channel != "Online" else 1.0
                    expected = 40 * _REGION_WEIGHT[region] * _SALES_CHANNEL_WEIGHT[channel] * base * weekday_factor
                    orders = max(0, round(expected * rng.uniform(0.85, 1.15)))
                    ticket_size = rng.uniform(52.0, 68.0) * (1.2 if channel == "Partner" else 1.0)
                    revenue = round(orders * ticket_size, 2)
                    values = (("revenue", revenue), ("orders", float(orders)))
                else:
                    weekday_factor = 0.6 if weekend else 1.0
                    expected = 25 * _REGION_WEIGHT[region] * _SUPPORT_CHANNEL_WEIGHT[channel] * base * weekday_factor
                    tickets = max(0, round(expected * rng.uniform(0.8, 1.2)))
                    escalations = round(tickets * rng.uniform(0.03, 0.09))
                    values = (("tickets", float(tickets)), ("escalations", float(escalations)))
                rows.append(Record(day=day, region=region, channel=channel, values=values))
    return tuple(rows)
