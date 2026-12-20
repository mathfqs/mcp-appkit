"""The mcp-views gallery: every card primitive, composition, variant and action in one view.

`mcp-views gallery` runs the preview host connected to this server. Toggle the
host theme to see the light and dark styles, switch to "Text fallback" to see
what a text-only client receives, and click the actions:

- prompt actions post a `ui/message` (see the Messages panel);
- tool actions call the app-only `gallery_refresh` and `gallery_apply` tools;
- link actions ask the host to open an `https://` page (`ui/open-link`).

`show_brand_theme` shows an issue triage board styled by a custom `Theme`
(brand tokens with `light` and `dark` variants, zero CSS): toggle the host theme
to see both variants. One card overrides the tool-level theme with its own.

Run it directly: `python -m mcp_views.apps.gallery` (stdio).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated, Literal

from pydantic import Field as Describe

from mcp_views.cards import (
    Action,
    Avatar,
    Badge,
    Card,
    Carousel,
    Diff,
    DiffField,
    Field,
    Grid,
    Image,
    ListBlock,
    ListItem,
    MCPViews,
    Metric,
    Stack,
    Status,
    Table,
    Text,
    Theme,
    Timeline,
    TimelineItem,
)

Section = Literal["all", "cards", "compositions", "diff"]

app = MCPViews(
    "mcp-views-gallery",
    title="mcp-views gallery",
    instructions="Use show_gallery to display every mcp-views card primitive, composition and action.",
)

_refreshes: dict[str, int] = {}

BRAND_THEME = Theme(
    accent="#2563EB",
    accent_text="#FFFFFF",
    radius="8px",
    font_family='Inter, "Segoe UI", system-ui, sans-serif',
    light=Theme(surface="#FFFFFF", surface_muted="#F5F8FC", text="#0B1628", border="#D9E1EC"),
    dark=Theme(surface="#0B1628", surface_muted="#112036", text="#F8FAFC", border="#1E3352"),
)
"""A brand theme: tokens only, with light and dark variants. Unset tokens follow the host.

The dark variant keeps the base accent: primary buttons are #2563EB with white text (5.17:1) in
both modes, the same as the default dark theme.
"""

URGENT_THEME = Theme(border="#2563EB")
"""A per-view override: a crisp blue border sets the urgent card apart.

It leaves the accent alone, so its buttons match the sibling cards; everything else inherits the brand theme.
"""

_ISSUES: tuple[tuple[str, str, str, Literal["ok", "info", "warning", "error", "pending"], str, str], ...] = (
    ("1042", "Checkout fails on saved cards", "Payments", "error", "Urgent", "Reported 14 times today"),
    ("1038", "Search ignores accents", "Search", "warning", "High", "Affects 3% of queries"),
    ("1031", "Dark mode contrast on badges", "Design system", "pending", "Normal", "Waiting for review"),
)


def hero_card() -> Card:
    return Card(
        id="hero",
        variant="hero",
        header="mcp-views 0.2",
        title="Declarative views for MCP Apps",
        subtitle="Typed Python in, a secure sandboxed View and a text fallback out.",
        body=[
            Text(text="Every block on this page is a Pydantic model. The View renders it with DOM APIs only."),
        ],
        actions=[
            Action.prompt(
                "Ask about cards", "Explain how mcp-views cards work in three bullet points.", style="primary"
            ),
            Action.tool("Review a diff", "show_gallery", {"section": "diff"}),
            Action.link("Project page", "https://github.com/mathfqs/mcp-views"),
        ],
        priority=10,
    )


def native_card() -> Card:
    return Card(
        id="native",
        title="Field Notes",
        subtitle="A paperback notebook, 48 pages",
        avatar=Avatar(alt="Paper Goods Co.", initials="PG"),
        badge=Badge(label="in stock", tone="success"),
        body=[
            Field(label="SKU", value="FN-048", copyable=True),
            Field(label="Price", value="$12.00", emphasis=True),
            Field(label="Supplier", value="Paper Goods Co.", muted=True),
            Metric(label="Units sold this week", value=1284, delta="+8.2%", trend="up"),
        ],
        actions=[
            Action.tool("Refresh stock", "gallery_refresh", {"item": "notebook"}),
            Action.prompt("Write a description", "Write a two-sentence product description for a pocket notebook."),
        ],
        footer="Updated a minute ago",
    )


def status_cards() -> list[Card]:
    states: Sequence[tuple[str, Literal["ok", "info", "warning", "error", "pending"], str]] = (
        ("Build", "ok", "All 214 checks passed"),
        ("Deploy", "pending", "Waiting for approval"),
        ("Latency", "warning", "p95 above 300 ms"),
        ("Backups", "error", "Last run failed"),
    )
    return [
        Card(
            id=f"status-{label.lower()}",
            variant="status",
            title=label,
            status=Status(label=state.capitalize() if state != "ok" else "Healthy", state=state, detail=detail),
        )
        for label, state, detail in states
    ]


def data_card() -> Card:
    return Card(
        id="data",
        title="Weekly report",
        subtitle="Tables, lists, timelines and metrics",
        body=[
            Grid(
                columns=3,
                items=[
                    Metric(label="Orders", value=342, delta="+12", trend="up"),
                    Metric(label="Returns", value=9, delta="-3", trend="down"),
                    Metric(label="Rating", value="4.8", unit="/ 5", trend="flat"),
                ],
            ),
            Table(
                caption="Top products",
                columns=["Product", "Units", "Revenue"],
                rows=[["Field Notes", 1284, "$15,408"], ["Desk Lamp", 312, "$9,048"], ["Mug", 640, "$7,040"]],
            ),
            ListBlock(
                title="Open tasks",
                ordered=True,
                items=[
                    ListItem(title="Restock notebooks", description="Supplier confirmed", badge=Badge(label="today")),
                    ListItem(title="Update price list", meta="Due Friday"),
                ],
            ),
            Timeline(
                title="Activity",
                items=[
                    TimelineItem(timestamp="09:12", title="Order shipped", description="Order 1042", tone="success"),
                    TimelineItem(timestamp="10:40", title="Refund requested", tone="warning"),
                    TimelineItem(timestamp="11:05", title="Ticket opened", description="Customer question"),
                ],
            ),
        ],
    )


def blocked_media_card() -> Card:
    return Card(
        id="empty-media",
        title="Blocked media",
        subtitle="Undeclared image domains become explicit placeholders",
        avatar=Avatar(src="https://images.example.com/u/1.png", alt="Blocked avatar", initials="BA", size="sm"),
        body=[
            Image(
                src="https://images.example.com/cover.png?signature=temporary",
                alt="Cover from an undeclared domain",
                caption="Not in resourceDomains, so the URL is removed before it reaches the View.",
                aspect_ratio="3:1",
                empty_label="Image unavailable",
            ),
        ],
    )


def empty_data_card() -> Card:
    return Card(
        id="empty-data",
        title="No data yet",
        subtitle="Empty tables and timelines say so",
        body=[
            Table(columns=["Item", "Qty"], rows=[], empty_label="No rows yet"),
            Timeline(items=[]),
        ],
    )


def empty_states() -> Grid:
    return Grid(title="Empty states", columns=2, items=[blocked_media_card(), empty_data_card()])


def carousel() -> Carousel:
    titles = (("Morning Pages", 3), ("Night Shift", 1), ("Blue Notebook", 5), ("Pocket Planner", 2))
    return Carousel(
        title="Carousel (sorted by priority)",
        cards=[
            Card(
                id=f"slide-{index}",
                title=title,
                subtitle=f"Priority {priority}",
                badge=Badge(label=f"#{priority}", tone="neutral"),
                body=[Field(label="Price", value=f"${8 + priority}.00")],
                actions=[Action.prompt("Compare", f"Compare {title} with similar notebooks.")],
                priority=priority,
            )
            for index, (title, priority) in enumerate(titles)
        ],
    )


def release_diff(applied: bool = False) -> Diff:
    if applied:
        return Diff(
            title="Price update applied",
            summary="The new price list is live.",
            fields=[DiffField(label="Price", before="$12.00", after="$13.50")],
        )
    return Diff.from_text(
        "Review the price update",
        "Field Notes: $12.00\nDesk Lamp: $29.00\nMug: $11.00",
        "Field Notes: $13.50\nDesk Lamp: $29.00\nMug: $10.00",
        summary="Two prices change. Confirm to apply them.",
        fields=[
            DiffField(label="Field Notes", before="$12.00", after="$13.50"),
            DiffField(label="Desk Lamp", before="$29.00", after="$29.00"),
            DiffField(label="Mug", before="$11.00", after="$10.00"),
        ],
        confirm_action=Action.tool("Apply changes", "gallery_apply", {"change": "prices"}, style="primary"),
        cancel_action=Action.prompt("Discuss first", "What are the risks of raising the notebook price?"),
    )


def gallery(section: Section = "all") -> Stack:
    items: list[Card | Carousel | Diff | Stack | Grid] = []
    if section in ("all", "cards"):
        items += [
            hero_card(),
            Grid(title="Status card states", columns=2, items=list(status_cards())),
            Grid(title="Native cards: fields, metrics, tables, lists", columns=2, items=[native_card(), data_card()]),
            empty_states(),
        ]
    if section in ("all", "compositions"):
        items.append(carousel())
    if section in ("all", "diff"):
        items.append(release_diff())
    return Stack(items=list(items), gap="lg")


@app.card_tool(title="Show the mcp-views gallery")
def show_gallery(
    section: Annotated[Section, Describe(description="Which part to show: all, cards, compositions or diff.")] = "all",
) -> Stack:
    """Show every mcp-views card primitive, composition, variant and action."""
    return gallery(section)


def triage_card(number: str, fixed: bool = False) -> Card:
    issue = next(item for item in _ISSUES if item[0] == number)
    _, title, area, state, priority, detail = issue
    urgent = state == "error" and not fixed
    return Card(
        id=f"issue-{number}",
        variant="status",
        header=f"Issue #{number}",
        title=title,
        subtitle=area,
        status=Status(label="Fixed", state="ok", detail="Closed by a tool action")
        if fixed
        else Status(label=priority, state=state, detail=detail),
        badge=Badge(label=area.lower(), tone="info"),
        body=[Field(label="Assignee", value="You" if fixed else "Unassigned", muted=not fixed)],
        actions=[]
        if fixed
        else [
            Action.tool("Mark as fixed", "gallery_triage", {"issue": number}, style="primary"),
            Action.prompt("Draft a reply", f"Draft a short status update for issue #{number}: {title}."),
        ],
        theme=URGENT_THEME if urgent else None,
    )


def brand_board() -> Stack:
    return Stack(
        title="Issue triage (custom brand Theme)",
        gap="lg",
        items=[
            Grid(
                columns=3,
                items=[
                    Metric(label="Open issues", value=3, delta="+1", trend="up"),
                    Metric(label="Urgent", value=1, trend="flat"),
                    Metric(label="Median age", value="2.5", unit="days", delta="-0.5", trend="down"),
                ],
            ),
            Grid(columns=3, items=[triage_card(number) for number, *_ in _ISSUES]),
        ],
    )


@app.card_tool(title="Show the brand Theme showcase", theme=BRAND_THEME)
def show_brand_theme() -> Stack:
    """Show an issue triage board styled by a custom brand Theme (light and dark variants, zero CSS)."""
    return brand_board()


@app.card_tool(visibility=["app"], title="Mark a gallery issue as fixed", theme=BRAND_THEME)
def gallery_triage(issue: str = "1042") -> Card:
    """Close a triage issue (called by the View's tool action)."""
    return triage_card(issue, fixed=True)


@app.card_tool(visibility=["app"], title="Refresh a gallery card")
def gallery_refresh(item: str = "notebook") -> Card:
    """Refresh the stock of a gallery item (called by the View's tool action)."""
    _refreshes[item] = _refreshes.get(item, 0) + 1
    count = _refreshes[item]
    card = native_card()
    return card.model_copy(
        update={
            "badge": Badge(label=f"refreshed x{count}", tone="info"),
            "footer": f"Stock refreshed {count} time(s) by a tool action",
        }
    )


@app.card_tool(visibility=["app"], title="Apply a gallery change")
def gallery_apply(change: str = "prices") -> Diff:
    """Apply the reviewed change (called by the Diff confirm action)."""
    return release_diff(applied=True)


mcp = app.server
"""The gallery MCP server."""


def main() -> None:
    app.main(prog="mcp-views-gallery")


if __name__ == "__main__":
    main()
