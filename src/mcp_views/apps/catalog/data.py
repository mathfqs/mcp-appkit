"""Sample data for the Catalog app: invented books, stores and prices (all fictional)."""

from __future__ import annotations

from dataclasses import dataclass

COVER_DOMAIN = "https://covers.example.com"


@dataclass(frozen=True)
class Book:
    id: str
    title: str
    author: str
    genre: str
    year: int
    price: float
    rating: float
    pages: int
    summary: str
    stock: dict[str, int]
    is_new: bool = False

    @property
    def cover_url(self) -> str:
        # A "signed" URL: it must reach the View only, never the text fallback.
        return f"{COVER_DOMAIN}/books/{self.id}.jpg?signature=demo-{self.id}-expires-3600"

    @property
    def total_stock(self) -> int:
        return sum(self.stock.values())


BOOKS: tuple[Book, ...] = (
    Book(
        id="quiet-orchard",
        title="The Quiet Orchard",
        author="Ines Calloway",
        genre="Fiction",
        year=2023,
        price=18.5,
        rating=4.6,
        pages=312,
        summary="Three generations keep a hillside orchard alive through a decade of droughts.",
        stock={"Downtown": 12, "Riverside": 4, "Online": 30},
        is_new=True,
    ),
    Book(
        id="signals-fog",
        title="Signals in the Fog",
        author="Tomas Reyes",
        genre="Mystery",
        year=2021,
        price=14.0,
        rating=4.2,
        pages=276,
        summary="A radio operator on a remote island decodes messages that should not exist.",
        stock={"Downtown": 0, "Riverside": 2, "Online": 9},
    ),
    Book(
        id="small-rivers",
        title="A Map of Small Rivers",
        author="Priya Lindqvist",
        genre="Nonfiction",
        year=2022,
        price=22.0,
        rating=4.8,
        pages=208,
        summary="A field guide to the streams that shape city neighborhoods, block by block.",
        stock={"Downtown": 6, "Riverside": 7, "Online": 15},
    ),
    Book(
        id="clockwork-harvest",
        title="Clockwork Harvest",
        author="Dana Okafor",
        genre="Science Fiction",
        year=2024,
        price=16.75,
        rating=4.4,
        pages=388,
        summary="Farm robots on a generation ship start keeping their own calendar.",
        stock={"Downtown": 3, "Riverside": 0, "Online": 0},
        is_new=True,
    ),
    Book(
        id="lighthouse-notes",
        title="Notes from the Lighthouse",
        author="Marco Ellison",
        genre="Nonfiction",
        year=2019,
        price=12.0,
        rating=4.0,
        pages=164,
        summary="Short essays written during forty winters at a coastal light station.",
        stock={"Downtown": 0, "Riverside": 0, "Online": 0},
    ),
)

GENRES: tuple[str, ...] = tuple(sorted({book.genre for book in BOOKS}))

PRICE_HISTORY: dict[str, list[tuple[str, str]]] = {
    book.id: [
        (f"{book.year}-03-01", f"Published at ${book.price - 2:.2f}"),
        (f"{book.year}-09-15", "Paperback edition released"),
        (f"{book.year + 1 if book.year < 2025 else book.year}-01-10", f"Price set to ${book.price:.2f}"),
    ]
    for book in BOOKS
}


def find_book(book_id: str) -> Book | None:
    return next((book for book in BOOKS if book.id == book_id), None)


def search(genre: str | None = None, query: str | None = None) -> list[Book]:
    needle = (query or "").strip().lower()
    return [
        book
        for book in BOOKS
        if (genre is None or book.genre.lower() == genre.strip().lower())
        and (not needle or needle in book.title.lower() or needle in book.author.lower())
    ]


def proposed_price(book: Book) -> float:
    """The next release price: +10%, rounded to the nearest quarter."""
    return round(book.price * 1.1 * 4) / 4
