"""Query validation, aggregation and text summaries for the Metrics Explorer.

Pure functions, no MCP imports: easy to unit test and to reuse. The server
module turns `InvalidQuery` into an `isError` tool result.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from datetime import date, timedelta

from mcp_appkit.apps.metrics_explorer import data
from mcp_appkit.apps.metrics_explorer.models import (
    DatasetOption,
    ExplorerOptions,
    ExplorerState,
    Filters,
    GroupRow,
    MetricDetail,
    MetricOption,
    Option,
    SeriesPoint,
    Totals,
)

MAX_LIST_ITEMS = 20
MAX_VALUE_LENGTH = 64
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MONTH_NAMES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class InvalidQuery(ValueError):
    """Raised for user-facing validation errors. The message is safe to show as is."""


# --------------------------------------------------------------------------- validation


def _choice(value: object, field: str, allowed: Sequence[str]) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidQuery(f"'{field}' must be one of: {', '.join(allowed)}.")
    normalized = value.strip().lower()
    for option in allowed:
        if option.lower() == normalized:
            return option
    shown = value if len(value) <= MAX_VALUE_LENGTH else value[:MAX_VALUE_LENGTH] + "..."
    raise InvalidQuery(f"Unknown {field} '{shown}'. Valid values: {', '.join(allowed)}.")


def _subset(values: Iterable[object] | None, field: str, allowed: Sequence[str]) -> list[str]:
    if values is None:
        return list(allowed)
    if isinstance(values, str):
        raise InvalidQuery(f"'{field}' must be a list of strings, for example [\"{allowed[0]}\"].")
    items = list(values)
    if len(items) > MAX_LIST_ITEMS:
        raise InvalidQuery(f"'{field}' accepts at most {MAX_LIST_ITEMS} values.")
    chosen = {_choice(item, field.rstrip("s"), allowed) for item in items}
    if not chosen:
        return list(allowed)
    return [option for option in allowed if option in chosen]


def _parse_date(value: object, field: str, default: date) -> date:
    if value is None or value == "":
        return default
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise InvalidQuery(f"'{field}' must be a date in YYYY-MM-DD format.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise InvalidQuery(f"'{field}' is not a valid calendar date: {value}.") from None
    if not data.START_DATE <= parsed <= data.END_DATE:
        raise InvalidQuery(
            f"'{field}' must be between {data.START_DATE.isoformat()} and {data.END_DATE.isoformat()} "
            f"(the range covered by the sample data)."
        )
    return parsed


def build_filters(
    *,
    dataset: object,
    group_by: object,
    metric: object = None,
    regions: Iterable[object] | None = None,
    channels: Iterable[object] | None = None,
    date_from: object = None,
    date_to: object = None,
) -> Filters:
    """Validate and normalize raw tool arguments. Raises `InvalidQuery` with a readable message."""
    dataset_id = _choice(dataset, "dataset", tuple(data.DATASETS))
    spec = data.DATASETS[dataset_id]
    group_by_id = _choice(group_by, "group_by", tuple(data.GROUP_BY))
    metric_id = spec.metrics[0].id if metric is None or metric == "" else _choice(metric, "metric", spec.metric_ids)
    start = _parse_date(date_from, "date_from", data.START_DATE)
    end = _parse_date(date_to, "date_to", data.END_DATE)
    if start > end:
        raise InvalidQuery(f"'date_from' ({start.isoformat()}) must not be after 'date_to' ({end.isoformat()}).")
    return Filters(
        dataset=dataset_id,
        group_by=group_by_id,
        metric=metric_id,
        regions=_subset(regions, "regions", data.REGIONS),
        channels=_subset(channels, "channels", spec.channels),
        date_from=start.isoformat(),
        date_to=end.isoformat(),
    )


# --------------------------------------------------------------------------- grouping


def _group_key(group_by: str) -> Callable[[data.Record], str]:
    if group_by == "region":
        return lambda record: record.region
    if group_by == "channel":
        return lambda record: record.channel
    if group_by == "month":
        return lambda record: record.day.strftime("%Y-%m")
    if group_by == "weekday":
        return lambda record: data.WEEKDAYS[record.day.weekday()]
    raise InvalidQuery(f"Unknown group_by '{group_by}'.")


def group_label(group_by: str, key: str) -> str:
    if group_by == "month":
        year, month = key.split("-")
        return f"{_MONTH_NAMES[int(month) - 1]} {year}"
    return key


def _all_keys(filters: Filters) -> list[str]:
    """Every possible key for the filter's grouping, in natural order (used to validate detail keys)."""
    if filters.group_by == "region":
        return list(filters.regions)
    if filters.group_by == "channel":
        return list(filters.channels)
    if filters.group_by == "weekday":
        return list(data.WEEKDAYS)
    start, end = date.fromisoformat(filters.date_from), date.fromisoformat(filters.date_to)
    keys: list[str] = []
    cursor = start.replace(day=1)
    while cursor <= end:
        keys.append(cursor.strftime("%Y-%m"))
        cursor = (cursor + timedelta(days=32)).replace(day=1)
    return keys


def _selected(filters: Filters) -> list[data.Record]:
    start, end = date.fromisoformat(filters.date_from), date.fromisoformat(filters.date_to)
    regions, channels = set(filters.regions), set(filters.channels)
    return [
        record
        for record in data.records(filters.dataset)
        if start <= record.day <= end and record.region in regions and record.channel in channels
    ]


def _days(filters: Filters) -> int:
    return (date.fromisoformat(filters.date_to) - date.fromisoformat(filters.date_from)).days + 1


def _metric_options(spec: data.DatasetSpec) -> list[MetricOption]:
    return [MetricOption(id=m.id, label=m.label, unit=m.unit) for m in spec.metrics]


def options_for(dataset_id: str) -> ExplorerOptions:
    spec = data.DATASETS[dataset_id]
    return ExplorerOptions(
        datasets=[
            DatasetOption(id=d.id, label=d.label, metrics=_metric_options(d), channels=list(d.channels))
            for d in data.DATASETS.values()
        ],
        group_by=[Option(id=key, label=label) for key, label in data.GROUP_BY.items()],
        metrics=_metric_options(spec),
        regions=list(data.REGIONS),
        channels=list(spec.channels),
        date_min=data.START_DATE.isoformat(),
        date_max=data.END_DATE.isoformat(),
    )


def query(filters: Filters) -> ExplorerState:
    """Aggregate the selected metric by the chosen dimension."""
    spec = data.DATASETS[filters.dataset]
    metric = spec.metric(filters.metric)
    key_of = _group_key(filters.group_by)
    sums: dict[str, float] = {}
    counts: dict[str, int] = {}
    selected = _selected(filters)
    for record in selected:
        key = key_of(record)
        sums[key] = sums.get(key, 0.0) + record.value(metric.id)
        counts[key] = counts.get(key, 0) + 1

    natural_order = _all_keys(filters)
    keys = [key for key in natural_order if key in sums]
    if filters.group_by in ("region", "channel"):
        keys.sort(key=lambda k: (-sums[k], k))

    total = round(sum(sums.values()), 2)
    rows = [
        GroupRow(
            key=key,
            label=group_label(filters.group_by, key),
            value=round(sums[key], 2),
            share=round(sums[key] / total, 4) if total else 0.0,
            records=counts[key],
        )
        for key in keys
    ]
    top = max(rows, key=lambda row: (row.value, row.key), default=None)
    days = _days(filters)
    totals = Totals(
        total=total,
        daily_average=round(total / days, 2),
        days=days,
        records=len(selected),
        groups=len(rows),
        top_key=top.key if top else None,
        top_label=top.label if top else None,
        top_share=top.share if top else 0.0,
    )
    return ExplorerState(
        filters=filters,
        dataset_label=spec.label,
        group_by_label=data.GROUP_BY[filters.group_by],
        metric_label=metric.label,
        unit=metric.unit,
        rows=rows,
        totals=totals,
        options=options_for(filters.dataset),
    )


def detail(filters: Filters, key: object) -> MetricDetail:
    """Daily series of the selected metric for one group."""
    if not isinstance(key, str) or not key.strip():
        raise InvalidQuery("'key' must be a non-empty string, for example a value from the table.")
    valid = _all_keys(filters)
    canonical = next((k for k in valid if k.lower() == key.strip().lower()), None)
    if canonical is None:
        shown = key if len(key) <= MAX_VALUE_LENGTH else key[:MAX_VALUE_LENGTH] + "..."
        raise InvalidQuery(
            f"Unknown key '{shown}' for group_by '{filters.group_by}' with the current filters. "
            f"Valid keys: {', '.join(valid)}."
        )
    spec = data.DATASETS[filters.dataset]
    metric = spec.metric(filters.metric)
    key_of = _group_key(filters.group_by)
    per_day: dict[date, float] = {}
    for record in _selected(filters):
        if key_of(record) == canonical:
            per_day[record.day] = per_day.get(record.day, 0.0) + record.value(metric.id)
    points = [SeriesPoint(date=day.isoformat(), value=round(value, 2)) for day, value in sorted(per_day.items())]
    values = [point.value for point in points]
    peak = max(points, key=lambda p: (p.value, p.date), default=None)
    total = round(sum(values), 2)
    return MetricDetail(
        filters=filters,
        key=canonical,
        label=group_label(filters.group_by, canonical),
        metric_label=metric.label,
        unit=metric.unit,
        points=points,
        total=total,
        average=round(total / len(values), 2) if values else 0.0,
        min=min(values, default=0.0),
        max=max(values, default=0.0),
        peak_date=peak.date if peak else None,
    )


# --------------------------------------------------------------------------- text for the model


def format_value(value: float, unit: str) -> str:
    if unit == "currency":
        return f"${value:,.2f}"
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"


def summarize_state(state: ExplorerState, *, include_rows: bool = False) -> str:
    """One readable paragraph for `content` (what the model and text-only hosts see)."""
    f, t = state.filters, state.totals
    metric = state.metric_label.lower()
    text = (
        f"{state.dataset_label} {metric} by {state.group_by_label.lower()} from {f.date_from} to {f.date_to}: "
        f"total {format_value(t.total, state.unit)} across {t.groups} groups "
        f"(daily average {format_value(t.daily_average, state.unit)}, {t.records:,} records)."
    )
    if t.top_label is not None:
        text += f" Top {state.group_by_label.lower()}: {t.top_label} with {t.top_share:.1%} of the total."
    if len(f.regions) < len(data.REGIONS):
        text += f" Regions: {', '.join(f.regions)}."
    if len(f.channels) < len(data.DATASETS[f.dataset].channels):
        text += f" Channels: {', '.join(f.channels)}."
    if include_rows and state.rows:
        lines = [f"- {row.label}: {format_value(row.value, state.unit)} ({row.share:.1%})" for row in state.rows]
        text += "\n" + "\n".join(lines)
    return text


def summarize_detail(result: MetricDetail) -> str:
    f = result.filters
    metric = result.metric_label.lower()
    if not result.points:
        return f"No {metric} data for {result.label} between {f.date_from} and {f.date_to}."
    return (
        f"{result.label} {metric} from {f.date_from} to {f.date_to}: total {format_value(result.total, result.unit)} "
        f"over {len(result.points)} days, daily average {format_value(result.average, result.unit)}, "
        f"peak {format_value(result.max, result.unit)} on {result.peak_date}."
    )
