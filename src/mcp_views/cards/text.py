"""Automatic text fallback for card views.

Text-only MCP clients (and the model itself) read the tool result's `content`,
not the View. `render_text_fallback(view)` turns any card view into short,
structured plain text: titles as headings, fields as `- Label: value`, tables as
pipe-separated rows, actions as a closing hint.

Media URLs (`Avatar.src`, `Image.src`) are never written: they may be temporary
or signed. Images are described by their `alt` text and caption only.
"""

from __future__ import annotations

from collections.abc import Iterable

from mcp_views.cards.models import (
    Action,
    Badge,
    Card,
    Carousel,
    Diff,
    Field,
    Grid,
    Image,
    ListBlock,
    Metric,
    Stack,
    Status,
    Table,
    Text,
    Timeline,
    ViewModel,
)

MAX_TABLE_ROWS = 25
MAX_LIST_ITEMS = 25
MAX_DIFF_LINES = 60
_STATE_LABELS = {"ok": "OK", "info": "Info", "warning": "Warning", "error": "Error", "pending": "Pending"}


def _clean(value: object) -> str:
    """One line of text: collapse whitespace and newlines."""
    return " ".join(str(value).split())


def _metric(metric: Metric) -> str:
    value = _clean(metric.value) + (f" {_clean(metric.unit)}" if metric.unit else "")
    extra = [_clean(part) for part in (metric.delta, metric.trend) if part is not None and part != ""]
    return f"- {_clean(metric.label)}: {value}" + (f" ({', '.join(extra)})" if extra else "")


def _status(status: Status) -> str:
    text = f"Status: {_clean(status.label)} [{_STATE_LABELS[status.state]}]"
    return text + (f" - {_clean(status.detail)}" if status.detail else "")


def _badges(badges: Iterable[Badge]) -> str:
    return "Tags: " + ", ".join(_clean(badge.label) for badge in badges)


def _image(image: Image) -> str:
    description = _clean(image.alt) if image.alt else _clean(image.empty_label)
    return f"Image: {description}" + (f" ({_clean(image.caption)})" if image.caption else "")


def _table(table: Table) -> list[str]:
    lines = [f"Table: {_clean(table.caption)}" if table.caption else "Table:"]
    if not table.rows:
        return [*lines, _clean(table.empty_label)]
    lines.append(" | ".join(_clean(column) for column in table.columns))
    lines.extend(" | ".join(_clean(cell) for cell in row) for row in table.rows[:MAX_TABLE_ROWS])
    if len(table.rows) > MAX_TABLE_ROWS:
        lines.append(f"... {len(table.rows) - MAX_TABLE_ROWS} more rows")
    return lines


def _list(block: ListBlock) -> list[str]:
    lines = [f"{_clean(block.title)}:"] if block.title else []
    if not block.items:
        return [*lines, _clean(block.empty_label)]
    for index, item in enumerate(block.items[:MAX_LIST_ITEMS], start=1):
        marker = f"{index}." if block.ordered else "-"
        line = f"{marker} {_clean(item.title)}"
        if item.badge:
            line += f" [{_clean(item.badge.label)}]"
        details = [_clean(part) for part in (item.description, item.meta) if part]
        if details:
            line += ": " + "; ".join(details)
        lines.append(line)
    if len(block.items) > MAX_LIST_ITEMS:
        lines.append(f"... {len(block.items) - MAX_LIST_ITEMS} more items")
    return lines


def _timeline(timeline: Timeline) -> list[str]:
    lines = [f"{_clean(timeline.title)}:" if timeline.title else "Timeline:"]
    if not timeline.items:
        return [*lines, _clean(timeline.empty_label)]
    for item in timeline.items[:MAX_LIST_ITEMS]:
        line = "- " + (f"{_clean(item.timestamp)} " if item.timestamp else "") + _clean(item.title)
        if item.description:
            line += f": {_clean(item.description)}"
        lines.append(line)
    if len(timeline.items) > MAX_LIST_ITEMS:
        lines.append(f"... {len(timeline.items) - MAX_LIST_ITEMS} more events")
    return lines


def _block(block: object) -> list[str]:
    if isinstance(block, Field):
        return [f"- {_clean(block.label)}: {_clean(block.value)}"]
    if isinstance(block, Metric):
        return [_metric(block)]
    if isinstance(block, Text):
        return [block.text.strip()]
    if isinstance(block, Table):
        return _table(block)
    if isinstance(block, ListBlock):
        return _list(block)
    if isinstance(block, Timeline):
        return _timeline(block)
    if isinstance(block, Image):
        return [_image(block)]
    if isinstance(block, Badge):
        return [_badges([block])]
    if isinstance(block, Status):
        return [_status(block)]
    return []


def _action(action: Action) -> str:
    if action.kind == "link" and action.href:
        return f"{_clean(action.label)} ({action.href})"
    return _clean(action.label)


def _actions(actions: Iterable[Action]) -> list[str]:
    labels = [_action(action) for action in actions]
    return [f"Actions in the view: {'; '.join(labels)}"] if labels else []


def _card(card: Card, level: int) -> list[str]:
    heading = "#" * min(level, 6)
    lines = [f"{_clean(card.header)}"] if card.header else []
    lines.append(f"{heading} {_clean(card.title)}")
    if card.subtitle:
        lines.append(_clean(card.subtitle))
    if card.status:
        lines.append(_status(card.status))
    if card.badge:
        lines.append(_badges([card.badge]))
    if card.avatar and card.avatar.alt:
        lines.append(f"Avatar: {_clean(card.avatar.alt)}")
    if card.image:
        lines.append(_image(card.image))
    for block in card.body:
        lines.extend(_node(block, level + 1))
    lines.extend(_actions(card.actions))
    if card.footer:
        lines.append(_clean(card.footer))
    return lines


def _diff(diff: Diff, level: int) -> list[str]:
    lines = [f"{'#' * min(level, 6)} {_clean(diff.title)}"]
    if diff.summary:
        lines.append(_clean(diff.summary))
    for change in diff.fields:
        before = _clean(change.before) if change.before is not None else "(none)"
        after = _clean(change.after) if change.after is not None else "(none)"
        if change.changed:
            lines.append(f"- {_clean(change.label)}: {before} -> {after}")
        else:
            lines.append(f"- {_clean(change.label)}: {after} (unchanged)")
    shown = [line for line in diff.lines if line.op != "same"][:MAX_DIFF_LINES]
    if shown:
        lines.append("Changes:")
        lines.extend(("+ " if line.op == "add" else "- ") + line.text.rstrip() for line in shown)
    hidden = sum(1 for line in diff.lines if line.op != "same") - len(shown)
    if hidden > 0:
        lines.append(f"... {hidden} more changed lines")
    lines.extend(_actions(action for action in (diff.confirm_action, diff.cancel_action) if action))
    return lines


def _node(node: object, level: int) -> list[str]:
    if isinstance(node, Card):
        return _card(node, level)
    if isinstance(node, Diff):
        return _diff(node, level)
    if isinstance(node, Carousel):
        lines = [f"{'#' * min(level, 6)} {_clean(node.title)}"] if node.title else []
        if not node.cards:
            return [*lines, _clean(node.empty_label)]
        inner = level + 1 if node.title else level
        for card in node.cards:
            lines.extend(["", *_card(card, inner)])
        return lines
    if isinstance(node, Stack | Grid):
        lines = [f"{'#' * min(level, 6)} {_clean(node.title)}"] if node.title else []
        inner = level + 1 if node.title else level
        for item in node.items:
            rendered = _node(item, inner)
            if rendered:
                if isinstance(item, Card | Diff | Carousel | Stack | Grid):
                    lines.append("")
                lines.extend(rendered)
        return lines
    return _block(node)


def render_text_fallback(view: ViewModel) -> str:
    """Plain text for text-only clients and the model. Never includes media URLs."""
    lines = _node(view, 1)
    text = "\n".join(lines).strip()
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    return text or "(empty view)"
