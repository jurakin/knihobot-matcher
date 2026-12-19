import asyncio
from datetime import datetime
from email.utils import parsedate_to_datetime
from functools import cached_property
from urllib.parse import urljoin

from pydantic import BaseModel
from rich.markup import escape
from rich.table import Table

from .adonis import AdonisClient
from .adonis.types import AdonisDetailType
from .bazos import BazosAdvert
from .claude import ClaudeMatch, ClaudeMatchWithUsage, ClaudeUsage, MatchedBook, MatchedPriceGroup
from .consts import BOOKBOT_SERVER, MIN_ESTIMATED_COUNT_TO_TAKE, MIN_GROUP_PROFIT, MIN_PROFIT, console
from .printing import MATCH_STYLES, link_cell, money, signed
from .utils import Link


class MatchedBookWithData(BaseModel):
    matched_book: MatchedBook
    adonis_data: AdonisDetailType | None

    @classmethod
    async def from_matched_book(cls, adonis: AdonisClient, matched_book: MatchedBook):
        adonis_data = (
            await adonis.mother_detail(matched_book.catalog_id) if matched_book.catalog_id is not None else None
        )

        return cls(
            matched_book=matched_book,
            adonis_data=adonis_data,
        )

    @property
    def wanted(self):
        if self.adonis_data is None:
            return None

        return self.adonis_data.buyback.wanted

    @property
    def min_buyback_discounted_price(self):
        if self.adonis_data is None:
            return None

        if self.adonis_data.buyback.expectedPriceRange is None:
            return None

        return self.adonis_data.buyback.expectedPriceRange.min_buyback_discount_price

    @property
    def min_selling_price(self) -> float | None:
        """What the store sells the book for (for a concrete listing: its real price)."""
        if self.adonis_data is None or self.adonis_data.buyback.expectedPriceRange is None:
            return None

        return self.adonis_data.buyback.expectedPriceRange.min_selling_price

    @property
    def catalog_link(self) -> Link | None:
        catalog_id = self.matched_book.catalog_id
        if catalog_id is None:
            return None

        return Link(
            urljoin(BOOKBOT_SERVER, f"/m/{catalog_id}"),
            str(catalog_id),
        )

    @property
    def title(self) -> str:
        if self.adonis_data is None:
            return self.matched_book.title

        return self.adonis_data.mother().title

    @property
    def author(self) -> str | None:
        if self.adonis_data is None:
            return self.matched_book.author

        return self.adonis_data.mother().authors_str() or self.matched_book.author

    @property
    def in_watchdog(self) -> bool | None:
        if self.adonis_data is None:
            return None

        return self.adonis_data.mother().is_in_watchdog()

    @property
    def counted(self) -> bool:
        """Whether the book's buyback counts towards the group's profit: wanted or watched, or fewer than 3 in stock."""
        if self.min_buyback_discounted_price is None:
            return False

        if self.wanted or self.in_watchdog:
            return True

        return self.in_stock_count is not None and self.in_stock_count <= 2

    @property
    def in_stock_count(self) -> int | None:
        if self.adonis_data is None:
            return None

        selected = next((variant for variant in self.adonis_data.variants.mother if variant.selected), None)

        return 0 if selected is None else selected.inStockCount


class MatchedPriceGroupWithData(BaseModel):
    cost_eur: float | None
    is_sold: bool
    books: list[MatchedBookWithData]

    @cached_property
    def profit(self):
        if self.is_sold:
            return 0

        return sum(book.min_buyback_discounted_price or 0 for book in self.books if book.counted) - (self.cost_eur or 0)

    @property
    def buy(self) -> bool:
        return not self.is_sold and self.profit >= MIN_GROUP_PROFIT

    @property
    def buyback(self) -> float:
        """Worst-case buyback of the books counted in `profit`."""
        return 0 if self.is_sold else self.profit + (self.cost_eur or 0)

    @classmethod
    async def from_matched_price_group(cls, adonis: AdonisClient, matched_price_group: MatchedPriceGroup):
        if matched_price_group.is_sold:
            books = []

        elif isinstance(matched_price_group.books, list):
            books = await asyncio.gather(
                *(MatchedBookWithData.from_matched_book(adonis, book) for book in matched_price_group.books)
            )

        else:
            books = [await MatchedBookWithData.from_matched_book(adonis, matched_price_group.books)]

        return cls(
            cost_eur=matched_price_group.cost_eur,
            is_sold=matched_price_group.is_sold,
            books=books,
        )


class AdvertPlan(BaseModel):
    advert: BazosAdvert
    generated_at: datetime
    comment: str
    is_interesting: bool
    estimated_book_count: int
    groups: list[MatchedPriceGroupWithData]
    claude_usage: ClaudeUsage | None = None  # what matching the advert cost

    @classmethod
    async def from_advert_and_claude_match(
        cls,
        adonis: AdonisClient,
        advert: BazosAdvert,
        claude_match: ClaudeMatch,
    ):
        groups = await asyncio.gather(
            *(MatchedPriceGroupWithData.from_matched_price_group(adonis, group) for group in claude_match.groups)
        )

        groups.sort(
            key=lambda group: (
                not group.is_sold,
                group.profit,
            ),
            reverse=True,
        )

        return cls(
            generated_at=datetime.now(),
            advert=advert,
            comment=claude_match.comment,
            is_interesting=claude_match.is_interesting,
            estimated_book_count=claude_match.estimated_book_count,
            groups=groups,
            claude_usage=claude_match.usage if isinstance(claude_match, ClaudeMatchWithUsage) else None,
        )

    @property
    def listed_at(self) -> datetime | None:
        """When the advert was posted (Bazos: "Sat, 07 Nov 2026 11:56:53 +0100"), in local time."""
        try:
            return parsedate_to_datetime(self.advert.from_).astimezone().replace(tzinfo=None)
        except (TypeError, ValueError):
            return None

    @property
    def days_listed(self) -> float | None:
        """How long the advert had been online when the plan was made."""
        if self.listed_at is None:
            return None

        return (self.generated_at - self.listed_at).total_seconds() / 86400

    @property
    def take_all(self) -> bool:
        """A big enough advert is taken whole, whatever the profit."""
        return self.estimated_book_count >= MIN_ESTIMATED_COUNT_TO_TAKE

    def buys(self, group: MatchedPriceGroupWithData) -> bool:
        return not group.is_sold and (self.take_all or group.buy)

    @property
    def to_buy(self) -> list[MatchedPriceGroupWithData]:
        return [group for group in self.groups if self.buys(group)]

    @property
    def unsold(self) -> list[MatchedPriceGroupWithData]:
        return [group for group in self.groups if not group.is_sold]

    @property
    def cost(self) -> float:
        """What the groups to buy cost (unknown prices count as 0)."""
        return sum(group.cost_eur or 0 for group in self.to_buy)

    @property
    def buyback(self) -> float:
        """Worst-case buyback of the groups to buy."""
        return sum(group.buyback for group in self.to_buy)

    @property
    def profit(self) -> float:
        """Worst-case profit of the groups to buy."""
        return sum(group.profit for group in self.to_buy)

    @property
    def roi(self) -> float | None:
        """Worst-case return on the money spent; None when it's free."""
        return self.profit / self.cost if self.cost else None

    @property
    def is_profitable(self) -> bool:
        return self.take_all or (bool(self.to_buy) and self.profit >= MIN_PROFIT)

    def photo_link(self, book: MatchedBookWithData) -> Link | str | None:
        """Link to the advert photo Claude found the book on (labelled like in the prompt: #0, #1, …)."""
        photo = book.matched_book.photo_index
        if photo is None:
            return None

        if not 0 <= photo < len(self.advert.images):
            return f"#{photo}?"  # Claude referenced a photo that doesn't exist

        return Link(self.advert.images[photo], f"#{photo}")

    def print(self):
        """
        This method was vibe-coded.
        """

        table = Table(header_style="bold cyan", expand=False, show_edge=False, pad_edge=False)
        table.add_column("#", justify="right", style="dim")
        table.add_column("Buy", justify="center")
        table.add_column("Title", max_width=40, overflow="ellipsis", no_wrap=True)
        table.add_column("Catalog", justify="right")
        table.add_column("Photo", justify="right")
        table.add_column("Match")
        table.add_column("Wanted", justify="center")
        table.add_column("InStock", justify="center")
        table.add_column("Watchdog", justify="center")
        table.add_column("Price", justify="right")
        table.add_column("Buyback €", justify="right")
        table.add_column("Profit €", justify="right")
        table.add_column("Comment", justify="right", max_width=30, overflow="ellipsis", no_wrap=True)

        for index, group in enumerate(self.groups, start=1):
            # Price, Buy and Profit belong to the whole group: shown on its first row only.
            group_cells = (
                str(index),
                "[bold green]✓[/]" if self.buys(group) else "",
            )
            price_cells = (
                money(group.cost_eur),
                "[dim]–[/]" if group.is_sold else signed(money(group.profit), group.profit),
            )

            if not group.books:
                # Sold groups carry no books (they aren't looked up in the catalog).
                table.add_row(
                    *group_cells,
                    "[dim]sold[/]" if group.is_sold else "[dim]no books[/]",
                    *["[dim]–[/]"] * 6,
                    price_cells[0],
                    "[dim]–[/]",
                    price_cells[1],
                    "",
                    style="strike dim" if group.is_sold else None,
                    end_section=True,
                )
                continue

            for book_index, book in enumerate(group.books):
                first = book_index == 0
                matched = book.matched_book

                title = escape(book.title)
                if book.author:
                    title += f" [dim]· {escape(book.author)}[/]"

                buyback = money(book.min_buyback_discounted_price)
                if not book.counted:
                    buyback = f"[dim]{buyback}[/]"  # neither wanted nor watched: not in the profit

                table.add_row(
                    *(group_cells if first else ("", "")),
                    title,
                    link_cell(book.catalog_link),
                    link_cell(self.photo_link(book)),
                    f"[{MATCH_STYLES[matched.match]}]{matched.match}[/]",
                    {True: "[green]yes[/]", False: "[red]no[/]", None: "[yellow]?[/]"}[book.wanted],
                    "[dim]–[/]" if book.in_stock_count is None else str(book.in_stock_count),
                    {True: "[bold cyan]yes[/]", False: "[dim]no[/]", None: "[dim]?[/]"}[book.in_watchdog],
                    price_cells[0] if first else "",
                    buyback,
                    price_cells[1] if first else "",
                    escape(matched.comment) if matched.comment else "[dim]–[/]",
                    end_section=book_index == len(group.books) - 1,
                )

        console.print(table)
        console.print(f"[dim]{escape(self.comment)}[/]")

        unsold = self.unsold

        if self.take_all:
            groups = self.to_buy
            label = (
                f"[bold green]✓ Take everything[/] [dim](~{self.estimated_book_count} books, "
                f"at least {MIN_ESTIMATED_COUNT_TO_TAKE} are taken whatever the profit)[/]"
            )
        elif self.is_profitable:
            groups = self.to_buy
            book_count = sum(len(group.books) for group in groups)
            label = f"[bold green]✓ Buy {len(groups)} of {len(unsold)} groups ({book_count} books)[/]"
        else:
            # What the whole advert would cost and earn, to show how far it is from profitable.
            groups = unsold
            label = f"[yellow]– Not profitable[/] [dim](all {len(groups)} unsold groups, need {MIN_PROFIT} € profit)[/]"

        cost = sum(group.cost_eur or 0 for group in groups)
        buyback = sum(group.buyback for group in groups)
        profit = buyback - cost
        books = [book for group in groups for book in group.books]
        unknown = sum(1 for book in books if book.adonis_data is None)
        unknown_price = sum(1 for group in groups if group.cost_eur is None)

        console.print(label)
        console.print(
            f"  Buy [bold]{money(cost)} €[/]   →   Sell [bold]{money(buyback)} €[/]"
            f"   =   Profit [bold]{signed(money(profit) + ' €', profit)}[/]"
            f"   [dim](~{self.estimated_book_count} books in the advert)[/]"
        )
        if unknown:
            console.print(f"  [dim]{unknown} book(s) not found in the catalog, counted as 0 €[/]")
        if unknown_price:
            console.print(f"  [yellow]{unknown_price} group(s) without a known price, counted as 0 €[/]")
