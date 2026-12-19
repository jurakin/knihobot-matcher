import re
from collections.abc import Mapping
from typing import Literal

import aiohttp
import anyio

from .types import BazosAdvert, BazosSearchResults

REGEX_ADVERT_ID = re.compile(r"/inzerat/(\d+)/")


def filter_out_none[K, V](mapping: Mapping[K, V | None]) -> Mapping[K, V]:
    return {k: v for k, v in mapping.items() if v is not None}


class BazosClient:
    def __init__(self, session: aiohttp.ClientSession) -> None:
        self.session = session

    async def query(
        self,
        query: str = "",
        price_from: int | None = None,
        price_to: int | None = None,
        zip_code: str | None = None,
        distance: int | None = None,
        sort: Literal["date", "price_asc", "price_desc"] = "date",
        section: str = "KN",  # books
    ):
        offset = 0
        limit = 100

        while True:
            async with self.session.get(
                "https://www.bazos.sk/api/v2/ads.php",
                params=filter_out_none(
                    {
                        "query": query,
                        "offset": offset,
                        "limit": limit,
                        "section": section,
                        "price_from": price_from,
                        "price_to": price_to,
                        "zip_code": zip_code,
                        "distance": distance,
                        "sort": sort,
                    }
                ),
            ) as response:
                response.raise_for_status()

                results = BazosSearchResults.validate_json(await response.content.read())

                if not results:
                    break

                for result in results:
                    yield result

            offset += limit

            await anyio.sleep(1)  # be kind

    async def detail(self, advert_id: int):
        async with self.session.get(
            "https://www.bazos.sk/api/v2/ad-detail-2.php",
            params={
                "ad_id": advert_id,
                "edit": "false",
            },
        ) as response:
            response.raise_for_status()

            return BazosAdvert.model_validate_json(await response.content.read())

    async def from_url(self, advert_url: str):
        return await self.detail(self.get_id(advert_url))

    @staticmethod
    def get_id(advert_url: str):
        match = re.search(REGEX_ADVERT_ID, advert_url)

        if match is None:
            raise ValueError("Given URL is not from Bazos.")

        return int(match.group(1))
