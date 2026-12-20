"""Catalog: a generic book catalog and release-review MCP App built with mcp-views cards.

| Tool              | Visibility | Returns                                                   |
| ----------------- | ---------- | --------------------------------------------------------- |
| `browse_catalog`  | model, app | `Carousel` of book cards (cover, badge, price, rating)    |
| `book_details`    | model, app | hero `Card` with metrics, editions `Table` and `Timeline` |
| `preview_release` | model, app | `Diff` of the next release, with confirm/cancel actions   |
| `check_stock`     | app        | status `Card` with stock per store (an `Action.tool`)     |
| `apply_release`   | app        | status `Card` confirming the release (an `Action.tool`)   |

Covers come from `https://covers.example.com`, declared in the View's CSP
`resourceDomains`. Their URLs are "signed" (they carry a token): they reach the
View, but never the text fallback the model reads.

Run it:

    uv run python -m mcp_views.apps.catalog                    # stdio
    uv run mcp-views preview --stdio "uv run python -m mcp_views.apps.catalog"
"""

from __future__ import annotations

from typing import Annotated

from mcp.types import CallToolResult
from pydantic import Field as Describe

from mcp_views.apps.catalog import data
from mcp_views.cards import (
    Action,
    Badge,
    Card,
    Carousel,
    Diff,
    DiffField,
    Field,
    Grid,
    Image,
    MCPViews,
    Metric,
    Status,
    Table,
    Text,
    Timeline,
    TimelineItem,
)

BookId = Annotated[str, Describe(description="Book id, as returned by browse_catalog (for example 'quiet-orchard').")]

app = MCPViews(
    "catalog",
    title="Book Catalog",
    instructions=(
        "Use browse_catalog to show books, book_details for one book and preview_release to review a price "
        "change before it is applied."
    ),
    resource_domains=[data.COVER_DOMAIN],
)

_released: dict[str, float] = {}


def _price(book: data.Book) -> float:
    return _released.get(book.id, book.price)


def _stock_status(book: data.Book) -> Status:
    total = book.total_stock
    if total == 0:
        return Status(label="Out of stock", state="error")
    if total < 10:
        return Status(label="Low stock", state="warning", detail=f"{total} left")
    return Status(label="In stock", state="ok", detail=f"{total} available")


def _cover(book: data.Book, ratio: str = "3:4") -> Image:
    return Image(src=book.cover_url, alt=f"Cover of {book.title}", aspect_ratio=ratio, empty_label="No cover")


def _not_found(book_id: str) -> CallToolResult:
    card = Card(
        variant="status",
        title="Book not found",
        status=Status(label="Unknown id", state="error", detail=book_id),
        body=[Text(text=f"Known ids: {', '.join(book.id for book in data.BOOKS)}.")],
    )
    return app.result(card, text=f"No book with id {book_id!r}. Use browse_catalog to list the ids.", is_error=True)


def book_card(book: data.Book) -> Card:
    return Card(
        id=book.id,
        header=book.genre,
        title=book.title,
        subtitle=f"by {book.author}",
        image=_cover(book),
        badge=Badge(label="New", tone="info") if book.is_new else None,
        status=_stock_status(book),
        body=[
            Field(label="Price", value=f"${_price(book):.2f}", emphasis=True),
            Field(label="Year", value=str(book.year)),
            Metric(label="Rating", value=f"{book.rating:.1f}", unit="/ 5"),
        ],
        actions=[
            Action.tool("Details", "book_details", {"book_id": book.id}, style="primary"),
            Action.tool("Check stock", "check_stock", {"book_id": book.id}),
            Action.prompt("Summarize", f"Give me a spoiler-free summary of '{book.title}' by {book.author}."),
        ],
        priority=int(book.is_new) * 10 + round(book.rating * 2),
    )


@app.card_tool(title="Browse the catalog")
def browse_catalog(
    genre: Annotated[str | None, Describe(description=f"Filter by genre: {', '.join(data.GENRES)}.")] = None,
    query: Annotated[str | None, Describe(description="Search in titles and authors.")] = None,
) -> Carousel:
    """Show the books of the catalog as a carousel of cards (new and best-rated first)."""
    books = data.search(genre, query)
    label = " / ".join(part for part in (genre, f'"{query}"' if query else None) if part) or "All books"
    return Carousel(
        title=f"{label} ({len(books)})",
        cards=[book_card(book) for book in books],
        empty_label="No books match this search.",
    )


@app.card_tool(title="Book details")
def book_details(book_id: BookId) -> Card | CallToolResult:
    """Show one book in detail: price, rating, stock, editions and history."""
    book = data.find_book(book_id)
    if book is None:
        return _not_found(book_id)
    history = [
        TimelineItem(timestamp=date, title=event, tone="success" if index == 0 else "neutral")
        for index, (date, event) in enumerate(data.PRICE_HISTORY[book.id])
    ]
    if book.id in _released:
        history.append(TimelineItem(timestamp="today", title=f"Price set to ${_released[book.id]:.2f}", tone="info"))
    return Card(
        id=book.id,
        variant="hero",
        header=book.genre,
        title=book.title,
        subtitle=f"by {book.author}, {book.year}",
        image=_cover(book, "21:9"),
        badge=Badge(label="New", tone="info") if book.is_new else Badge(label=book.genre),
        body=[
            Text(text=book.summary),
            Grid(
                columns=3,
                items=[
                    Metric(label="Price", value=f"${_price(book):.2f}"),
                    Metric(label="Rating", value=f"{book.rating:.1f}", unit="/ 5", trend="up"),
                    Metric(label="Pages", value=book.pages),
                ],
            ),
            Table(
                caption="Editions",
                columns=["Format", "Pages", "Price"],
                rows=[
                    ["Hardcover", book.pages, f"${_price(book) + 8:.2f}"],
                    ["Paperback", book.pages, f"${_price(book):.2f}"],
                    ["E-book", book.pages, f"${_price(book) * 0.6:.2f}"],
                ],
            ),
            Timeline(title="History", items=history),
        ],
        actions=[
            Action.tool("Preview price update", "preview_release", {"book_id": book.id}, style="primary"),
            Action.prompt("Similar books", f"Recommend three books similar to '{book.title}'."),
            Action.link("Publisher page", f"https://example.com/books/{book.id}"),
        ],
        footer=f"Catalog id: {book.id}",
    )


@app.card_tool(visibility=["app"], title="Check stock")
def check_stock(book_id: BookId) -> Card | CallToolResult:
    """Stock per store for one book (called from the View)."""
    book = data.find_book(book_id)
    if book is None:
        return _not_found(book_id)
    return Card(
        id=f"{book.id}-stock",
        variant="status",
        title=f"Stock: {book.title}",
        status=_stock_status(book),
        body=[
            Table(
                columns=["Store", "Copies"],
                rows=[[store, count] for store, count in book.stock.items()],
            )
        ],
        actions=[Action.tool("Back to details", "book_details", {"book_id": book.id})],
    )


@app.card_tool(title="Preview a price release")
def preview_release(book_id: BookId) -> Diff | CallToolResult:
    """Review the next price release of a book before applying it."""
    book = data.find_book(book_id)
    if book is None:
        return _not_found(book_id)
    current = _price(book)
    proposed = data.proposed_price(book)
    return Diff(
        title=f"Release: {book.title}",
        summary="The list price goes up 10%. E-book pricing follows automatically.",
        fields=[
            DiffField(label="List price", before=f"${current:.2f}", after=f"${proposed:.2f}"),
            DiffField(label="E-book price", before=f"${current * 0.6:.2f}", after=f"${proposed * 0.6:.2f}"),
            DiffField(label="Format", before="Paperback", after="Paperback"),
        ],
        confirm_action=Action.tool("Apply release", "apply_release", {"book_id": book.id}, style="primary"),
        cancel_action=Action.prompt("Ask first", f"Is a 10% price increase reasonable for '{book.title}'?"),
    )


@app.card_tool(visibility=["app"], title="Apply a price release")
def apply_release(book_id: BookId) -> Card | CallToolResult:
    """Apply the reviewed price release (called from the Diff confirm action)."""
    book = data.find_book(book_id)
    if book is None:
        return _not_found(book_id)
    before = _price(book)
    _released[book.id] = data.proposed_price(book)
    return Card(
        variant="status",
        title="Release applied",
        subtitle=book.title,
        status=Status(label="Live", state="ok", detail=f"${before:.2f} -> ${_released[book.id]:.2f}"),
        actions=[Action.tool("Open details", "book_details", {"book_id": book.id})],
    )


mcp = app.server
"""The Catalog MCP server."""


def main() -> None:
    app.main(prog="catalog")


if __name__ == "__main__":
    main()
