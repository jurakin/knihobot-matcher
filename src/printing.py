"""Colorful terminal output for an advert's plan (books table + buy / sell / profit totals)."""

from rich.markup import escape

from .utils import Link

MATCH_STYLES = {"exact": "green", "edition_uncertain": "yellow", "title_only": "dark_orange", "none": "red"}


def money(value: float | None) -> str:
    return "–" if value is None else f"{value:.2f}"


def money_range(low: float | None, high: float | None) -> str:
    if low is None or high is None:
        return "–"
    return money(low) if abs(high - low) < 0.005 else f"{money(low)} – {money(high)}"


def signed(text: str, value: float | None) -> str:
    """Green for profit, red for loss."""
    if value is None:
        return f"[dim]{text}[/]"
    return f"[green]{text}[/]" if value > 0 else f"[red]{text}[/]"


def link_cell(link: Link | str | None) -> str:
    if link is None:
        return "[dim]–[/]"
    if isinstance(link, str):
        return f"[red]{escape(link)}[/]"  # e.g. a photo number out of range
    return f"[link={link.url}]{escape(link.text)}[/link]"
