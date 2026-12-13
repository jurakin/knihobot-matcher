import traceback
from typing import Literal

from ..adonis import AdonisClient
from .mcp_factory import Mcp, McpBlock, McpServer, mcp_tool

MAX_EDITION_COVERS = 12
MAX_IMAGE_IDS = 5


class CatalogServer(McpServer):
    """Claude's tools over the Adonis catalog."""

    name = "catalog"

    def __init__(self, adonis: AdonisClient):
        self.adonis = adonis

    async def _cover(self, label: str, filename: str, size: Literal[100, 160, 200, 300]) -> list[McpBlock]:
        try:
            data = await self.adonis.book_cover(filename, size)

        except Exception:  # noqa: BLE001
            traceback.print_exc()
            return [Mcp.text(f"{label} - cover failed to download")]

        return [Mcp.text(label), Mcp.image(data)]  # covers are always .webp

    @mcp_tool(
        "query",
        "Searches the catalog by ONE criterion: "
        "title, author name or ISBN. Returns only distinct titles, not every edition. "
        "The returned catalog_id points to one representative edition; use `detail` to see all editions of that title.",
        {"query": str},
    )
    async def query(self, args: dict):
        grandmothers = await self.adonis.grandmothers_query(args["query"])

        yield Mcp.json(
            [
                {
                    "title": grandmother.grandmothers_title,
                    "publisher": grandmother.publisher,
                    "author": grandmother.authors_name,
                    "catalog_id": grandmother.highlight_mother_id,
                }
                for grandmother in grandmothers.items
            ]
        )

    @mcp_tool(
        "detail",
        "Returns details of a catalog_id (one edition) and the list of all editions of the same title "
        "(different publisher / year / cover, same language). translations_count tells how many language versions exist; "
        "use `translations` to list them.",
        {"catalog_id": int},
    )
    async def detail(self, args: dict):
        catalog_id = args["catalog_id"]

        detail = await self.adonis.mother_detail(catalog_id)
        mother = detail.mother()

        yield Mcp.json(
            {
                "catalog_id": catalog_id,
                "title": mother.title,
                "publisher": mother.publisher,
                "author": mother.authors_str(),
                "year": mother.year,
                "isbn10": mother.isbn10,
                "isbn13": mother.isbn13,
                "pageCount": mother.pageCount,
                "annotation": mother.annotation,
                "translation_languages": [
                    child.grandmother.languages_str()
                    for child in detail.variants.grandmother
                    if child.grandmother.languageIds
                ],
            }
        )

        yield Mcp.text("Editions (with small cover previews):")

        variants = detail.variants.mother[:MAX_EDITION_COVERS]
        hidden = len(detail.variants.mother) - len(variants)

        for variant in variants:
            label = f"#{variant.mother.id} ({variant.mother.publisher}, {variant.mother.year})"

            if not variant.image:
                yield Mcp.text(f"{label} - no cover")
                continue

            try:
                data = await self.adonis.book_cover(variant.image.file, 100)

            except Exception:  # noqa: BLE001
                traceback.print_exc()
                yield Mcp.text(f"{label} - cover failed to download")
                continue

            yield Mcp.text(label)
            yield Mcp.image(data)

        if hidden > 0:
            yield Mcp.text(f"... and {hidden} more editions not shown.")

    @mcp_tool(
        "translations",
        "Returns language versions (translations) of the title of a catalog_id. Slow, call only when the book "
        "in the advert is in a different language than the found title.",
        {"catalog_id": int},
    )
    async def translations(self, args: dict):
        detail = await self.adonis.mother_detail(args["catalog_id"])

        for variant in detail.variants.grandmother:
            mother = (await self.adonis.grandmother_detail(variant.product.grandmotherId)).mother()

            yield Mcp.json(
                {
                    "catalog_id": mother.id,
                    "title": mother.title,
                    "publisher": mother.publisher,
                    "year": mother.year,
                    "languages": variant.grandmother.languages_str(),
                    "isbn13": mother.isbn13,
                    "isbn10": mother.isbn10,
                }
            )

    @mcp_tool(
        "image",
        f"Returns cover images for up to {MAX_IMAGE_IDS} catalog_ids at once, so you can compare them with the photos in the advert.",
        {"catalog_ids": list[int]},
    )
    async def image(self, args: dict):
        catalog_ids = args["catalog_ids"][:MAX_IMAGE_IDS]

        for catalog_id in catalog_ids:
            try:
                detail = await self.adonis.mother_detail(int(catalog_id))

            except Exception:  # noqa: BLE001
                traceback.print_exc()
                yield Mcp.text(f"#{catalog_id} - failed")
                continue

            images = detail.product.images
            mother = detail.mother()

            label = f"#{mother.id} ({mother.publisher}, {mother.year})"

            if not images:
                yield Mcp.text(f"{label} - no cover")
                continue

            try:
                data = await self.adonis.book_cover(images[0].file, 300)

            except Exception:  # noqa: BLE001
                traceback.print_exc()
                yield Mcp.text(f"{label} - cover failed to download")
                continue

            yield Mcp.text(label)
            yield Mcp.image(data)
