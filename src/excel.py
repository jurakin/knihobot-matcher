"""
Excel report: an overview of the profitable adverts + one sheet per advert, best first.

Each table is an Excel Table written by Polars. Formulas use plain cell addresses (M12, $L$12:$L$20), not Table
references like [@Cost]: those show #NAME? in LibreOffice and other spreadsheet apps.
One row per book; a price group's Cost and Profit Min are on its first row only, so totals count each group once.
Change "Buy" on a group's first row in Excel and the KPIs above the table (totals of the rows marked "yes") follow.
Rows of a price group share a shade that alternates between groups; a green Buyback Min counts towards Profit Min.
"""

import math
from collections.abc import Sequence

import polars as pl
from xlsxwriter import Workbook
from xlsxwriter.format import Format
from xlsxwriter.utility import xl_col_to_name, xl_range_abs
from xlsxwriter.worksheet import Worksheet

from .plan import AdvertPlan, MatchedBookWithData, MatchedPriceGroupWithData
from .utils import Link

MONEY = '#,##0.00 "€"'
DATETIME = "yyyy-mm-dd hh:mm:ss"
USD = '#,##0.00 "$"'
DURATION = "[m]:ss"  # minutes:seconds of a fraction of a day
TABLE_STYLE = "Table Style Medium 2"
# Advert sheets shade whole groups instead of banding rows
GROUPED_TABLE_STYLE = {"style": "Table Style Light 1", "banded_rows": False}
GROUP_FILL = "#DDEBF7"
NOTE_CHARS_PER_LINE = 180  # rough characters per line of the wrapped note across an advert sheet's table

PALETTE = {  # name -> (fill, text)
    "good": ("#C6EFCE", "#006100"),
    "warn": ("#FFEB9C", "#9C5700"),
    "orange": ("#FCD5B4", "#974706"),
    "bad": ("#FFC7CE", "#9C0006"),
    "info": ("#DDEBF7", "#1F4E78"),
    "neutral": ("#EDEDED", "#595959"),
}

# Column order of an advert's table.
BOOK_COLUMNS = [
    "Group",
    "Buy",
    "Sold",
    "Title",
    "Author",
    "Catalog",
    "Photo",
    "Match",
    "Wanted",
    "Watchdog",
    "In Stock",
    "Shop Price",
    "Buyback Min",
    "Cost",
    "Profit Min",
    "Comment",
]

BOOK_SCHEMA = {
    "Group": pl.Int64,
    "Buy": pl.String,
    "Sold": pl.String,
    "Title": pl.String,
    "Author": pl.String,
    "Catalog": pl.String,
    "Photo": pl.String,
    "Match": pl.String,
    "Wanted": pl.String,
    "Watchdog": pl.String,
    "In Stock": pl.Int64,
    "Shop Price": pl.Float64,
    "Buyback Min": pl.Float64,
    "Cost": pl.Float64,
    "Profit Min": pl.Float64,
    "Comment": pl.String,
}

MONEY_WIDTH = 100  # px: wide enough for the KPI totals above the money columns

OVERVIEW_COLUMNS = [
    "#",
    "Advert",
    "Strategy",
    "Location",
    "Days Listed",
    "Books",
    "Cost",
    "Buyback Min",
    "Profit Min",
    "ROI Min",
    "Bazos",
    "Generated",
    "Claude Cost",
    "Claude Time",
    "Note",
]


def yes_no(value: bool | None) -> str | None:
    return None if value is None else ("yes" if value else "no")


def link_text(link: Link | str | None) -> str | None:
    return link.text if isinstance(link, Link) else link


class Styles:
    def __init__(self, workbook: Workbook):
        self.workbook = workbook
        self.title = workbook.add_format({"bold": True, "font_size": 16, "font_color": "#1F3864"})
        self.subtitle = workbook.add_format({"italic": True, "font_color": "#2E75B6"})
        self.label = workbook.add_format({"bold": True, "font_size": 8, "font_color": "#595959"})
        self.kpi_money = workbook.add_format({"bold": True, "font_size": 14, "num_format": MONEY})
        self.kpi_int = workbook.add_format({"bold": True, "font_size": 14})
        self.kpi_text = workbook.add_format({"bold": True, "font_size": 14})
        self.money = workbook.add_format({"num_format": MONEY})
        self.group_fill = workbook.add_format({"bg_color": GROUP_FILL})
        self.wrap = workbook.add_format({"text_wrap": True, "valign": "top"})
        self.struck = workbook.add_format({"font_strikeout": True, "font_color": "#A6A6A6"})
        self.colors = {
            name: workbook.add_format({"bg_color": fill, "font_color": text}) for name, (fill, text) in PALETTE.items()
        }

    def equals(self, value: str, color: str) -> dict:
        """Conditional format: cell == value → palette color."""
        return {"type": "cell", "criteria": "==", "value": f'"{value}"', "format": self.colors[color]}

    def sign(self) -> list[dict]:
        """Conditional format: green when positive, red when negative."""
        return [
            {"type": "cell", "criteria": ">", "value": 0, "format": self.colors["good"]},
            {"type": "cell", "criteria": "<", "value": 0, "format": self.colors["bad"]},
        ]


def write_formula(sheet: Worksheet, row: int, col: int, formula: str, cell_format: Format, value: float | str) -> None:
    """Worksheet.write_formula with `value` (the result stored for apps that don't recalculate) typed correctly.
    XlsxWriter leaves it unannotated with default 0, so type checkers think it must be an int."""
    sheet.write_formula(row, col, formula, cell_format, value)  # pyright: ignore[reportArgumentType]


def sheet_name(name: str, used: set[str]) -> str:
    """Excel sheet names: max 31 chars, no []:*?/\\, unique (case-insensitive)."""
    cleaned = " ".join("".join(" " if char in "[]:*?/\\" else char for char in name).split())
    base = cleaned.strip("'")[:31].strip() or "Sheet"
    candidate, number = base, 2
    while candidate.lower() in used:
        suffix = f" ({number})"
        candidate, number = base[: 31 - len(suffix)] + suffix, number + 1
    used.add(candidate.lower())
    return candidate


def internal(sheet: str) -> str:
    return "internal:'" + sheet.replace("'", "''") + "'!A1"


# One table row: the group, its book (None for a group without books, e.g. sold) and whether it's the group's first row
Row = tuple[int, MatchedPriceGroupWithData, MatchedBookWithData | None, bool]


def table_rows(advert_plan: AdvertPlan) -> list[Row]:
    rows: list[Row] = []
    for number, group in enumerate(advert_plan.groups, start=1):
        if not group.books:
            rows.append((number, group, None, True))
        for index, book in enumerate(group.books):
            rows.append((number, group, book, index == 0))
    return rows


def book_record(advert_plan: AdvertPlan, row: Row) -> dict:
    number, group, book, first = row
    record = {
        "Group": number,
        "Buy": "yes" if advert_plan.buys(group) else None,
        "Sold": "yes" if group.is_sold else None,
        "Cost": group.cost_eur if first else None,
        "Profit Min": None if group.is_sold or not first else group.profit,
    }
    if book is None:
        return record | {"Title": "sold" if group.is_sold else "no books"}

    return record | {
        "Title": book.title,
        "Author": book.author,
        "Catalog": link_text(book.catalog_link),
        "Photo": link_text(advert_plan.photo_link(book)),
        "Match": book.matched_book.match,
        "Wanted": "maybe" if book.wanted is None else yes_no(book.wanted),
        "Watchdog": yes_no(book.in_watchdog),
        "In Stock": book.in_stock_count,
        "Shop Price": book.min_selling_price,
        "Buyback Min": book.min_buyback_discounted_price,
        "Comment": book.matched_book.comment,
    }


def write_advert_sheet(styles: Styles, sheet: Worksheet, table: str, advert_plan: AdvertPlan):
    advert = advert_plan.advert
    rows = table_rows(advert_plan)

    # --- Title, links and notes -------------------------------------------------------
    sheet.write(0, 0, advert.title, styles.title)
    sheet.write(
        1,
        0,
        f"Buy {len(advert_plan.to_buy)} of {len(advert_plan.unsold)} groups for {advert_plan.cost:.2f} €, "
        f"profit min {advert_plan.profit:.2f} €",
        styles.subtitle,
    )
    sheet.write_url(2, 0, advert.url, string=f"Advert: {advert.url}")
    sheet.write_url(3, 0, internal("Overview"), string="← Overview")

    listed = (
        "Listed: unknown"
        if advert_plan.listed_at is None or advert_plan.days_listed is None
        else f"Listed: {advert_plan.listed_at:%Y-%m-%d %H:%M} ({advert_plan.days_listed:.0f} days before generating)"
    )
    usage = advert_plan.claude_usage
    claude = (
        "Claude: unknown"
        if usage is None
        else f"Claude: {'?' if usage.cost_usd is None else f'{usage.cost_usd:.2f} $'}, "
        f"{usage.duration_s:.0f} s, {usage.turns} turns"
    )
    notes = [
        f"Generated: {advert_plan.generated_at:%Y-%m-%d %H:%M:%S}",
        f"Location: {advert.locality} ({advert.zip_code})",
        listed,
        claude,
        f"Estimated count: {advert_plan.estimated_book_count}",
        "Shop Price = what the store sells the book for; Buyback = what it pays at the 80 % discount price",
        "Green Buyback Min = counted in Profit Min (wanted, watched, or fewer than 3 in stock)",
    ]
    for offset, note in enumerate(notes):
        sheet.write(4 + offset, 0, note)

    # The note is long: merged across the table's width and wrapped. Excel doesn't size merged rows, so estimate.
    note_row = 4 + len(notes)
    note = f"Note: {advert_plan.comment}"
    sheet.merge_range(note_row, 0, note_row, len(BOOK_COLUMNS) - 1, note, styles.wrap)
    sheet.set_row(note_row, 15 * max(1, math.ceil(len(note) / NOTE_CHARS_PER_LINE)))
    notes.append(note)

    # --- KPIs: totals of the rows marked "yes", each above its own column -------------
    kpi_row = 5 + len(notes)
    header_row = kpi_row + 3
    first, last = header_row + 1, header_row + max(len(rows), 1)

    def column_range(column: str) -> str:
        col = BOOK_COLUMNS.index(column)
        return xl_range_abs(first, col, last, col)

    def bought(column: str) -> str:
        return f'SUMIFS({column_range(column)},{column_range("Buy")},"yes")'

    # (label, formula, format, value now): the value is stored too, for apps that don't recalculate on open
    kpis = {
        "Buy": (
            "BOOKS TO BUY",
            f'=COUNTIFS({column_range("Buy")},"yes",{column_range("Sold")},"<>yes")',
            styles.kpi_int,
            sum(len(group.books) for group in advert_plan.to_buy),
        ),
        "Cost": ("COST", f"={bought('Cost')}", styles.kpi_money, advert_plan.cost),
        "Buyback Min": (
            "BUYBACK MIN",
            f"={bought('Profit Min')}+{bought('Cost')}",
            styles.kpi_money,
            advert_plan.buyback,
        ),
        "Profit Min": ("PROFIT MIN", f"={bought('Profit Min')}", styles.kpi_money, advert_plan.profit),
    }
    for column, (label, formula, cell_format, value) in kpis.items():
        col = BOOK_COLUMNS.index(column)
        sheet.write(kpi_row, col, label, styles.label)
        write_formula(sheet, kpi_row + 1, col, formula, cell_format, value)

    sheet.write(kpi_row, BOOK_COLUMNS.index("Title"), "ADVERT PRICE", styles.label)
    sheet.write(kpi_row + 1, BOOK_COLUMNS.index("Title"), advert.price_formatted, styles.kpi_text)

    # --- The table ------------------------------------------------------------------------
    frame = pl.DataFrame([book_record(advert_plan, row) for row in rows], schema=BOOK_SCHEMA)

    frame.write_excel(
        workbook=styles.workbook,
        worksheet=sheet,
        position=(header_row, 0),
        table_name=table,
        table_style=GROUPED_TABLE_STYLE,
        column_formats={("Shop Price", "Buyback Min", "Cost", "Profit Min"): MONEY},
        conditional_formats={
            "Buy": [styles.equals("yes", "good")],
            "Sold": [styles.equals("yes", "neutral")],
            "Match": [
                styles.equals("exact", "good"),
                styles.equals("edition_uncertain", "warn"),
                styles.equals("title_only", "orange"),
                styles.equals("none", "bad"),
            ],
            "Wanted": [styles.equals("yes", "good"), styles.equals("no", "bad"), styles.equals("maybe", "warn")],
            "Watchdog": [styles.equals("yes", "info")],
            "In Stock": [
                {"type": "cell", "criteria": ">", "value": 0, "format": styles.colors["neutral"]},
                {"type": "cell", "criteria": "==", "value": 0, "format": styles.colors["info"]},
            ],
            "Profit Min": styles.sign(),
        },
        column_widths={
            "Group": 45,
            "Title": 280,
            "Author": 170,
            "Comment": 420,
            "Shop Price": MONEY_WIDTH,
            "Buyback Min": MONEY_WIDTH,
            "Cost": MONEY_WIDTH,
            "Profit Min": MONEY_WIDTH,
        },
        autofit=True,
    )

    # --- Books counted in the profit: Buyback Min in green ---------------------------------------
    # A conditional format, not a cell format: those would lose to the group shade below.
    for index, (_, _, book, _) in enumerate(rows, start=header_row + 1):
        if book is not None and book.counted:
            col = BOOK_COLUMNS.index("Buyback Min")
            sheet.conditional_format(
                index, col, index, col, {"type": "formula", "criteria": "=TRUE", "format": styles.colors["good"]}
            )

    # --- Links (Polars writes plain text; replace those cells) ------------------------------
    for index, (_, _, book, _) in enumerate(rows, start=header_row + 1):
        if book is None:
            continue
        for column, link in (("Catalog", book.catalog_link), ("Photo", advert_plan.photo_link(book))):
            if isinstance(link, Link):
                sheet.write_url(index, BOOK_COLUMNS.index(column), link.url, string=link.text)

    # --- Sold groups: whole row struck through ------------------------------------------------
    if rows:
        sold_cell = f"${xl_col_to_name(BOOK_COLUMNS.index('Sold'))}{first + 1}"
        sheet.conditional_format(
            first,
            0,
            last,
            len(BOOK_COLUMNS) - 1,
            {
                "type": "formula",
                "criteria": f'={sold_cell}="yes"',
                "format": styles.struck,
            },
        )

        # Added after the table's own conditional formats, so their colors win over the group shade
        group_cell = f"${xl_col_to_name(BOOK_COLUMNS.index('Group'))}{first + 1}"
        sheet.conditional_format(
            first,
            0,
            last,
            len(BOOK_COLUMNS) - 1,
            {"type": "formula", "criteria": f"=ISODD({group_cell})", "format": styles.group_fill},
        )


def write_overview_sheet(styles: Styles, sheet: Worksheet, plans: Sequence[AdvertPlan], names: Sequence[str]):
    sheet.write(0, 0, "Profitable adverts", styles.title)
    sheet.write(1, 0, "Sorted by worst-case profit. Click an advert to open its sheet.", styles.subtitle)

    header_row = 3
    frame = pl.DataFrame(
        [
            {
                "#": position,
                "Advert": advert_plan.advert.title,
                "Strategy": "everything" if advert_plan.take_all else "pick groups",
                "Location": advert_plan.advert.locality,
                "Days Listed": advert_plan.days_listed,
                "Books": f"{sum(len(g.books) for g in advert_plan.to_buy)} / {sum(len(g.books) for g in advert_plan.unsold)}",
                "Cost": advert_plan.cost,
                "Buyback Min": advert_plan.buyback,
                "Profit Min": advert_plan.profit,
                "ROI Min": advert_plan.roi,
                "Bazos": "open",
                "Generated": advert_plan.generated_at,
                "Claude Cost": advert_plan.claude_usage.cost_usd if advert_plan.claude_usage else None,
                "Claude Time": advert_plan.claude_usage.duration_s / 86400 if advert_plan.claude_usage else None,
                "Note": advert_plan.comment,
            }
            for position, advert_plan in enumerate(plans, start=1)
        ],
        schema={
            "#": pl.Int64,
            "Advert": pl.String,
            "Strategy": pl.String,
            "Location": pl.String,
            "Days Listed": pl.Float64,
            "Books": pl.String,
            "Cost": pl.Float64,
            "Buyback Min": pl.Float64,
            "Profit Min": pl.Float64,
            "ROI Min": pl.Float64,
            "Bazos": pl.String,
            "Generated": pl.Datetime("us"),
            "Claude Cost": pl.Float64,
            "Claude Time": pl.Float64,  # in days: Excel's time unit
            "Note": pl.String,
        },
        orient="row",
    )

    frame.write_excel(
        workbook=styles.workbook,
        worksheet=sheet,
        position=(header_row, 0),
        table_name="Overview",
        table_style=TABLE_STYLE,
        column_formats={
            ("Cost", "Buyback Min", "Profit Min"): MONEY,
            "ROI Min": "0.0%",
            "Days Listed": "0",
            "Generated": DATETIME,
            "Claude Cost": USD,
            "Claude Time": DURATION,
            "Note": styles.wrap,
        },
        conditional_formats={
            "Strategy": [styles.equals("everything", "good"), styles.equals("pick groups", "info")],
            "Profit Min": "data_bar",
        },
        column_totals={
            "Cost": "sum",
            "Buyback Min": "sum",
            "Profit Min": "sum",
            "Claude Cost": "sum",
            "Claude Time": "sum",
        },
        column_widths={
            "#": 30,
            "Advert": 320,
            "Note": 480,
            "Cost": MONEY_WIDTH,
            "Buyback Min": MONEY_WIDTH,
            "Profit Min": MONEY_WIDTH,
            "Generated": 130,
        },
        autofit=True,
        freeze_panes=(header_row + 1, 2),
    )

    for index, (advert_plan, name) in enumerate(zip(plans, names), start=header_row + 1):
        sheet.write_url(index, OVERVIEW_COLUMNS.index("Advert"), internal(name), string=advert_plan.advert.title)
        sheet.write_url(index, OVERVIEW_COLUMNS.index("Bazos"), advert_plan.advert.url, string="open")


def write_book_report(path: str, plans: Sequence[AdvertPlan]) -> str | None:
    """Overview + one sheet per profitable advert, best first. Returns None (and writes nothing) if none is profitable."""
    profitable = sorted((p for p in plans if p.is_profitable), key=lambda p: p.profit, reverse=True)
    if not profitable:
        return None

    with Workbook(path) as workbook:
        styles = Styles(workbook)
        used = {"overview"}
        overview = workbook.add_worksheet("Overview")
        names = [sheet_name(advert_plan.advert.title, used) for advert_plan in profitable]

        for number, (advert_plan, name) in enumerate(zip(profitable, names), start=1):
            write_advert_sheet(styles, workbook.add_worksheet(name), f"Books{number}", advert_plan)

        write_overview_sheet(styles, overview, profitable, names)

    return path
