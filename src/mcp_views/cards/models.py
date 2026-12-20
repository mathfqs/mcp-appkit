"""Typed, declarative card models (Pydantic v2).

Every model serializes to plain JSON with a `type` discriminator, which is what
the card View (`cards.js`) renders from `structuredContent`. `extra="forbid"`
keeps the shape honest: a typo in a field name fails at construction time on the
server, not silently in the browser.

Content primitives: `Card`, `Field`, `Badge`, `Status`, `Avatar`, `Image`,
`Metric`, `Table`, `ListBlock` (also `CardList`, `List`, `ListSection`),
`Timeline`, `Text`.

Actions: `Action.prompt(...)`, `Action.tool(...)`, `Action.link(...)`.

Theming: `Theme` (validated brand tokens, with `light`/`dark` variants) and `merge_themes`.

Compositions: `Carousel`, `Stack`, `Grid`, `Diff`.
"""

from __future__ import annotations

import difflib
import re
from typing import Annotated, Any, ClassVar, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Discriminator, field_validator, model_validator
from pydantic import Field as PydanticField

Tone = Literal["neutral", "info", "success", "warning", "danger"]
State = Literal["ok", "info", "warning", "error", "pending"]
Trend = Literal["up", "down", "flat"]
Variant = Literal["native", "status", "hero"]
ActionKind = Literal["prompt", "tool", "link"]
ActionStyle = Literal["primary", "secondary", "danger"]
Size = Literal["sm", "md", "lg"]

Scalar = str | int | float
"""Display values: numbers are accepted and formatted as text (`1234` -> `"1,234"`)."""

MAX_TEXT = 4000
MAX_ITEMS = 200
_ASPECT_RATIO = re.compile(r"[1-9][0-9]{0,2}[:/][1-9][0-9]{0,2}\Z")
_TOOL_NAME = re.compile(r"[A-Za-z0-9_.\-/]{1,128}\Z")


def _to_text(value: Any) -> Any:
    """Accept numbers (and booleans) where display text is expected."""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, int | float):
        return f"{value:,}" if isinstance(value, int) else f"{value:,.2f}".rstrip("0").rstrip(".")
    return value


def is_http_url(value: str) -> bool:
    """True for an absolute `http:`/`https:` URL with a host and no embedded credentials."""
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    return not any(ord(ch) < 0x21 or ord(ch) == 0x7F for ch in value)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=MAX_TEXT, validate_assignment=True)


# --------------------------------------------------------------------------- theme

# Every token pattern is anchored with \Z (no trailing newline), uses [0-9] (ASCII digits only) and
# literal spaces (never \s, which matches newlines). cards.js re-checks the same rules in the browser.
_NUM = r"([0-9]{1,3}(?:\.[0-9]{1,4})?)(%?)"
_SEP = r" {0,2}, {0,2}"
_HEX_COLOR = re.compile(r"#(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})\Z")
_RGB_COLOR = re.compile(rf"rgba?\( {{0,2}}{_NUM}{_SEP}{_NUM}{_SEP}{_NUM}(?:{_SEP}{_NUM})? {{0,2}}\)\Z")
_HSL_COLOR = re.compile(
    rf"hsla?\( {{0,2}}([0-9]{{1,3}}(?:\.[0-9]{{1,4}})?)(deg)?{_SEP}{_NUM}{_SEP}{_NUM}(?:{_SEP}{_NUM})? {{0,2}}\)\Z"
)
_RADIUS = re.compile(r"[0-9]{1,3}(?:\.[0-9]{1,3})?(?:px|rem)\Z")
_FONT_NAME = r"(?:[A-Za-z][A-Za-z0-9 \-]{0,63}|\"[A-Za-z0-9][A-Za-z0-9 \-]{0,63}\"|'[A-Za-z0-9][A-Za-z0-9 \-]{0,63}')"
_FONT_FAMILY = re.compile(rf"{_FONT_NAME}(?: {{0,2}}, {{0,2}}{_FONT_NAME}){{0,7}}\Z")
_MAX_FONT_FAMILY = 256


def _alpha_ok(value: str | None, percent: str | None) -> bool:
    return value is None or float(value) <= (100 if percent else 1)


def is_theme_color(value: str) -> bool:
    """A safe CSS color: `#RGB`, `#RRGGBB`, `#RRGGBBAA`, `rgb()`/`rgba()` or `hsl()`/`hsla()` with bounded values."""
    if _HEX_COLOR.match(value):
        return True
    match = _RGB_COLOR.match(value)
    if match:
        r, rp, g, gp, b, bp, a, ap = match.groups()
        channels = ((r, rp), (g, gp), (b, bp))
        return all(float(v) <= (100 if p else 255) for v, p in channels) and _alpha_ok(a, ap)
    match = _HSL_COLOR.match(value)
    if match:
        h, _deg, s, sp, lightness, lp, a, ap = match.groups()
        return float(h) <= 360 and bool(sp and lp) and float(s) <= 100 and float(lightness) <= 100 and _alpha_ok(a, ap)
    return False


def is_theme_radius(value: str) -> bool:
    """A safe, non-negative length in `px` or `rem` (for example `0px`, `12px`, `0.75rem`)."""
    return bool(_RADIUS.match(value))


def is_theme_font_family(value: str) -> bool:
    """Up to 8 comma-separated font names: letters, digits, spaces and hyphens, optionally quoted."""
    return len(value) <= _MAX_FONT_FAMILY and bool(_FONT_FAMILY.match(value))


class Theme(_Model):
    """Brand design tokens for a view, in Python, without writing CSS.

    Every token is optional: an unset token keeps the host theme (the host's style
    variables, or the built-in light/dark defaults). `light` and `dark` hold
    per-mode overrides that switch live when the host changes its theme; a
    variant cannot have its own `light`/`dark`.

    Tokens are validated strictly (no `;`, braces, `url(`, comments, quotes outside
    font names, or newlines can get through) and applied in the View with
    `style.setProperty` on CSS custom properties, never as CSS text.

        Theme(
            accent="#2563EB",
            radius="12px",
            font_family="Inter, system-ui, sans-serif",
            dark=Theme(surface="#0F172A", text="#E2E8F0"),
        )

    In dark mode primary buttons use white text by default: keep the accent dark enough for it
    (#2563EB gives 5.17:1), or set `accent_text`. Accent text (info tone, avatar initials) is
    lightened automatically in dark mode.
    """

    COLOR_TOKENS: ClassVar[tuple[str, ...]] = ("accent", "accent_text", "surface", "surface_muted", "text", "border")
    TOKENS: ClassVar[tuple[str, ...]] = (*COLOR_TOKENS, "radius", "font_family")

    accent: str | None = PydanticField(default=None, description="Primary buttons, links, focus, info tone.")
    accent_text: str | None = PydanticField(default=None, description="Text on accent backgrounds.")
    surface: str | None = PydanticField(default=None, description="Card background.")
    surface_muted: str | None = PydanticField(default=None, description="Secondary backgrounds (tables, chips).")
    text: str | None = PydanticField(default=None, description="Primary text color.")
    border: str | None = PydanticField(
        default=None, description="Card borders and dividers; actions keep the shared control hairline."
    )
    radius: str | None = PydanticField(default=None, description="Corner radius, `px` or `rem`.")
    font_family: str | None = PydanticField(default=None, description="Comma-separated font names.")
    light: Theme | None = PydanticField(default=None, description="Overrides used when the host theme is light.")
    dark: Theme | None = PydanticField(default=None, description="Overrides used when the host theme is dark.")

    @field_validator("accent", "accent_text", "surface", "surface_muted", "text", "border")
    @classmethod
    def _check_color(cls, value: str | None) -> str | None:
        if value is not None and not is_theme_color(value):
            raise ValueError("a color token must be #RGB, #RRGGBB, #RRGGBBAA, rgb(), rgba(), hsl() or hsla()")
        return value

    @field_validator("radius")
    @classmethod
    def _check_radius(cls, value: str | None) -> str | None:
        if value is not None and not is_theme_radius(value):
            raise ValueError("radius must be a non-negative number with a px or rem unit, for example '12px'")
        return value

    @field_validator("font_family")
    @classmethod
    def _check_font(cls, value: str | None) -> str | None:
        if value is not None and not is_theme_font_family(value):
            raise ValueError("font_family must be comma-separated font names (letters, digits, spaces, hyphens)")
        return value

    @model_validator(mode="after")
    def _check_variants(self) -> Theme:
        for name in ("light", "dark"):
            variant = getattr(self, name)
            if variant is not None and (variant.light is not None or variant.dark is not None):
                raise ValueError(f"the '{name}' variant cannot have its own light or dark variant")
        return self

    def tokens(self, mode: Literal["light", "dark"] | None = None) -> dict[str, str]:
        """The tokens set for `mode` (the variant first, then the base); unset tokens are left out."""
        variant = getattr(self, mode) if mode else None
        resolved: dict[str, str] = {}
        for name in self.TOKENS:
            value = getattr(variant, name) if variant is not None else None
            if value is None:
                value = getattr(self, name)
            if value is not None:
                resolved[name] = value
        return resolved


def merge_themes(base: Theme | None, override: Theme | None) -> Theme | None:
    """`override` on top of `base`, token by token and per mode (for example app-level, then tool-level).

    For each mode, a token resolves to the first one set among: the override's
    variant, the override's base, the base's variant, the base's base. Tokens
    unset everywhere stay unset, so the host theme still applies.
    """
    if base is None or override is None:
        return override if base is None else base
    merged: dict[str, Any] = {}
    for name in Theme.TOKENS:
        top = getattr(override, name)
        merged[name] = top if top is not None else getattr(base, name)
    for mode in ("light", "dark"):
        over_variant: Theme | None = getattr(override, mode)
        base_variant: Theme | None = getattr(base, mode)
        values: dict[str, Any] = {}
        for name in Theme.TOKENS:
            value = getattr(over_variant, name) if over_variant is not None else None
            if value is None and getattr(override, name) is None and base_variant is not None:
                value = getattr(base_variant, name)
            if value is not None:
                values[name] = value
        merged[mode] = Theme(**values) if values else None
    return Theme(**merged)


# --------------------------------------------------------------------------- primitives


class Badge(_Model):
    """A small label, for example a category or a flag."""

    type: Literal["badge"] = "badge"
    label: str
    tone: Tone = "neutral"


class Status(_Model):
    """A state with a label and an optional detail line."""

    type: Literal["status"] = "status"
    label: str
    state: State = "info"
    detail: str | None = None


class Avatar(_Model):
    """A round picture. Without an allowed `src` it renders `initials` (or the first letter of `alt`)."""

    type: Literal["avatar"] = "avatar"
    src: str | None = None
    alt: str = ""
    initials: str | None = PydanticField(default=None, max_length=3)
    size: Size = "md"


class Image(_Model):
    """A picture with an explicit empty state.

    `src` must be an `http:`/`https:` URL whose origin is declared in the view's
    CSP `resourceDomains`; otherwise it is dropped before it reaches the View and
    the empty state (`empty_label`) is shown instead. `src` never appears in the
    text fallback.
    """

    type: Literal["image"] = "image"
    src: str | None = None
    alt: str = ""
    caption: str | None = None
    aspect_ratio: str | None = PydanticField(default=None, description="For example '16:9' or '1/1'.")
    empty_label: str = "No image"

    @field_validator("aspect_ratio")
    @classmethod
    def _check_ratio(cls, value: str | None) -> str | None:
        if value is not None and not _ASPECT_RATIO.match(value):
            raise ValueError("aspect_ratio must look like '16:9' or '4/3'")
        return value


class Field(_Model):
    """A label and a value."""

    type: Literal["field"] = "field"
    label: str
    value: Scalar
    emphasis: bool = False
    copyable: bool = False
    muted: bool = False

    @field_validator("value", mode="before")
    @classmethod
    def _coerce(cls, value: Any) -> Any:
        return _to_text(value)


class Metric(_Model):
    """A key number with an optional unit, delta and trend."""

    type: Literal["metric"] = "metric"
    label: str
    value: Scalar
    unit: str | None = None
    delta: Scalar | None = None
    trend: Trend | None = None

    @field_validator("value", "delta", mode="before")
    @classmethod
    def _coerce(cls, value: Any) -> Any:
        return _to_text(value)


class Text(_Model):
    """A paragraph of plain text."""

    type: Literal["text"] = "text"
    text: str
    muted: bool = False


class Table(_Model):
    """A simple table of text cells."""

    type: Literal["table"] = "table"
    columns: list[str] = PydanticField(min_length=1, max_length=20)
    rows: list[list[Scalar]] = PydanticField(default_factory=list[list[Scalar]], max_length=MAX_ITEMS)
    caption: str | None = None
    empty_label: str = "No rows"

    @field_validator("rows", mode="before")
    @classmethod
    def _coerce_cells(cls, rows: Any) -> Any:
        if isinstance(rows, list):
            return [[_to_text(cell) for cell in row] if isinstance(row, list | tuple) else row for row in rows]
        return rows

    @model_validator(mode="after")
    def _check_widths(self) -> Table:
        for index, row in enumerate(self.rows):
            if len(row) != len(self.columns):
                raise ValueError(f"row {index} has {len(row)} cells, expected {len(self.columns)}")
        return self


class ListItem(_Model):
    """One entry of a `ListBlock`."""

    title: str
    description: str | None = None
    meta: str | None = None
    badge: Badge | None = None


class ListBlock(_Model):
    """A list of items (exported as `CardList`, `List` and `ListSection` too)."""

    type: Literal["list"] = "list"
    items: list[ListItem] = PydanticField(default_factory=list[ListItem], max_length=MAX_ITEMS)
    title: str | None = None
    ordered: bool = False
    empty_label: str = "Nothing to show"


class TimelineItem(_Model):
    """One event of a `Timeline`."""

    title: str
    timestamp: str | None = None
    description: str | None = None
    tone: Tone = "neutral"


class Timeline(_Model):
    """Events in order (the order you give)."""

    type: Literal["timeline"] = "timeline"
    items: list[TimelineItem] = PydanticField(default_factory=list[TimelineItem], max_length=MAX_ITEMS)
    title: str | None = None
    empty_label: str = "No events yet"


# --------------------------------------------------------------------------- actions


class Action(_Model):
    """A button in the View. Build one with `Action.prompt`, `Action.tool` or `Action.link`.

    - `prompt`: the View suggests a follow-up message to the model (`ui/message`).
    - `tool`: the View calls a server tool (`tools/call`). Give that tool
      `visibility=["app"]` when the model should not call it; hosts reject a View's
      call to a tool without `"app"`. A tool that returns a card result replaces
      the current view.
    - `link`: the host opens an `http:`/`https:` URL (`ui/open-link`).
    """

    type: Literal["action"] = "action"
    kind: ActionKind
    label: str = PydanticField(min_length=1, max_length=80)
    style: ActionStyle = "secondary"
    message: str | None = None
    tool_name: str | None = None
    arguments: dict[str, Any] = PydanticField(default_factory=dict[str, Any])
    href: str | None = None

    @model_validator(mode="after")
    def _check_kind(self) -> Action:
        if self.kind == "prompt" and not self.message:
            raise ValueError("a prompt action needs 'message'")
        if self.kind == "tool" and not (self.tool_name and _TOOL_NAME.match(self.tool_name)):
            raise ValueError("a tool action needs a valid 'tool_name'")
        if self.kind == "link" and not (self.href and is_http_url(self.href)):
            raise ValueError("a link action needs an absolute http: or https: 'href'")
        return self

    @classmethod
    def prompt(cls, label: str, prompt: str, *, style: ActionStyle = "secondary") -> Action:
        """A follow-up prompt the user can send to the model (`ui/message`)."""
        return cls(kind="prompt", label=label, message=prompt, style=style)

    @classmethod
    def tool(
        cls,
        label: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        style: ActionStyle = "secondary",
    ) -> Action:
        """A call to a server tool from the View (`tools/call`), usually an app-only tool."""
        return cls(kind="tool", label=label, tool_name=tool_name, arguments=dict(arguments or {}), style=style)

    @classmethod
    def link(cls, label: str, url: str, *, style: ActionStyle = "secondary") -> Action:
        """A link the host opens in a new tab (`ui/open-link`), `http:`/`https:` only."""
        return cls(kind="link", label=label, href=url, style=style)


# --------------------------------------------------------------------------- card

Block = Annotated[
    Field | Metric | Text | Table | ListBlock | Timeline | Image | Badge | Status,
    Discriminator("type"),
]
"""A content primitive: it can go in a card body or directly in a `Stack`/`Grid`."""


class Card(_Model):
    """The main building block: a header, optional media, body blocks and actions.

    Variants: `native` (a plain surface), `status` (accent stripe from `status.state`),
    `hero` (large title and a wide image).
    """

    type: Literal["card"] = "card"
    id: str | None = PydanticField(default=None, max_length=100)
    title: str
    subtitle: str | None = None
    variant: Variant = "native"
    header: str | None = PydanticField(default=None, description="A small line above the title.")
    badge: Badge | None = None
    status: Status | None = None
    avatar: Avatar | None = None
    image: Image | None = None
    body: list[BodyItem] = PydanticField(default_factory=list["BodyItem"], max_length=MAX_ITEMS)
    actions: list[Action] = PydanticField(default_factory=list[Action], max_length=8)
    footer: str | None = None
    priority: int = PydanticField(default=0, description="Higher first in a Carousel sorted by priority.")
    theme: Theme | None = PydanticField(default=None, description="Brand tokens for this view and its children.")


# --------------------------------------------------------------------------- compositions


class Carousel(_Model):
    """Cards in a horizontal, scrollable row. `sort="priority"` puts higher priority first (stable)."""

    type: Literal["carousel"] = "carousel"
    title: str | None = None
    cards: list[Card] = PydanticField(default_factory=list[Card], max_length=MAX_ITEMS)
    sort: Literal["priority", "order"] = "priority"
    empty_label: str = "Nothing to show"
    theme: Theme | None = PydanticField(default=None, description="Brand tokens for this view and its children.")

    @model_validator(mode="after")
    def _sort(self) -> Carousel:
        if self.sort == "priority":
            ordered = sorted(self.cards, key=lambda card: -card.priority)
            if ordered != self.cards:
                object.__setattr__(self, "cards", ordered)
        return self


class DiffField(_Model):
    """One changed (or unchanged) value in a `Diff`."""

    label: str
    before: Scalar | None = None
    after: Scalar | None = None

    @field_validator("before", "after", mode="before")
    @classmethod
    def _coerce(cls, value: Any) -> Any:
        return _to_text(value)

    @property
    def changed(self) -> bool:
        return self.before != self.after


class DiffLine(_Model):
    """One line of a text diff: `add`, `remove` or `same`."""

    op: Literal["add", "remove", "same"]
    text: str


class Diff(_Model):
    """A before/after review with optional confirm and cancel actions."""

    type: Literal["diff"] = "diff"
    title: str
    summary: str | None = None
    fields: list[DiffField] = PydanticField(default_factory=list[DiffField], max_length=MAX_ITEMS)
    lines: list[DiffLine] = PydanticField(default_factory=list[DiffLine], max_length=2000)
    confirm_action: Action | None = None
    cancel_action: Action | None = None
    theme: Theme | None = PydanticField(default=None, description="Brand tokens for this view and its children.")

    @classmethod
    def from_text(cls, title: str, before: str, after: str, **kwargs: Any) -> Diff:
        """Build a line diff of two texts (unchanged lines are kept for context)."""
        lines: list[DiffLine] = []
        for line in difflib.ndiff(before.splitlines(), after.splitlines()):
            code, text = line[:2], line[2:]
            if code == "+ ":
                lines.append(DiffLine(op="add", text=text))
            elif code == "- ":
                lines.append(DiffLine(op="remove", text=text))
            elif code == "  ":
                lines.append(DiffLine(op="same", text=text))
        return cls(title=title, lines=lines, **kwargs)


class Stack(_Model):
    """Items one after another, vertically (default) or horizontally."""

    type: Literal["stack"] = "stack"
    items: list[Node] = PydanticField(default_factory=list["Node"], max_length=MAX_ITEMS)
    direction: Literal["vertical", "horizontal"] = "vertical"
    gap: Size = "md"
    title: str | None = None
    theme: Theme | None = PydanticField(default=None, description="Brand tokens for this view and its children.")


class Grid(_Model):
    """Items in a responsive grid of up to `columns` columns."""

    type: Literal["grid"] = "grid"
    items: list[Node] = PydanticField(default_factory=list["Node"], max_length=MAX_ITEMS)
    columns: int = PydanticField(default=2, ge=1, le=6)
    gap: Size = "md"
    title: str | None = None
    theme: Theme | None = PydanticField(default=None, description="Brand tokens for this view and its children.")


Node = Annotated[
    Card
    | Carousel
    | Diff
    | Stack
    | Grid
    | Field
    | Metric
    | Text
    | Table
    | ListBlock
    | Timeline
    | Image
    | Badge
    | Status,
    Discriminator("type"),
]
"""Anything that can go in a `Stack` or a `Grid`."""

BodyItem = Annotated[
    Field | Metric | Text | Table | ListBlock | Timeline | Image | Badge | Status | Stack | Grid,
    Discriminator("type"),
]
"""Anything that can go in a card body: a content primitive, or a `Stack`/`Grid` of them (and of cards)."""

View = Annotated[Card | Carousel | Diff | Stack | Grid, Discriminator("type")]
"""The root of a card view."""

ViewModel = Card | Carousel | Diff | Stack | Grid
"""The same union, without the discriminator annotation (for `isinstance` checks and signatures)."""

Theme.model_rebuild()
Card.model_rebuild()
Carousel.model_rebuild()
Stack.model_rebuild()
Grid.model_rebuild()

CardList = ListBlock
List = ListBlock
ListSection = ListBlock


class ViewEnvelope(_Model):
    """The `structuredContent` of a card result: a version tag plus the view."""

    KIND: ClassVar[str] = "mcp-views/cards"

    kind: Literal["mcp-views/cards"] = "mcp-views/cards"
    version: Literal[1] = 1
    view: View
    theme: Theme | None = PydanticField(default=None, description="Tokens for the whole view (app and tool level).")
