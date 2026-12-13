import traceback
from io import BytesIO
from typing import Literal

import aiohttp
import anyio
from async_lru import alru_cache

from .types import (
    AdonisDetail,
    AdonisDetailType,
    AdonisGrandmothersQuery,
    AdonisLeadStatus,
)


class AdonisClient:
    def __init__(self, session: aiohttp.ClientSession) -> None:
        self.session = session
        self.adonis_semaphore = anyio.Semaphore(10)
        self.cdn_semaphore = anyio.Semaphore(10)

    # type=mother m473297
    # type=book m3987197

    @alru_cache
    async def grandmother_detail(self, granny_id: int) -> AdonisDetailType:
        async with self.adonis_semaphore:
            print("GRANNY", granny_id)
            try:
                async with self.session.get(
                    f"https://bookbot.sk/adonis/v1/products/grandmother/{int(granny_id)}"
                ) as response:
                    response.raise_for_status()

                    return AdonisDetail.validate_json(await response.read())
            except:
                traceback.print_exc()
                raise

    @alru_cache
    async def mother_detail(self, mother_id: int) -> AdonisDetailType:
        async with self.adonis_semaphore:
            print("MOMMY", mother_id)

            try:
                async with self.session.get(
                    f"https://bookbot.sk/adonis/v1/products/mother/{int(mother_id)}"
                ) as response:
                    response.raise_for_status()

                    content = await response.read()

                    if b"redirect" in content:
                        print(content)

                    return AdonisDetail.validate_json(content)
            except:
                traceback.print_exc()
                raise

    async def grandmothers_query(self, query: str) -> AdonisGrandmothersQuery:
        async with (
            self.adonis_semaphore,
            self.session.get("https://bookbot.sk/adonis/v5/grandmothers", params={"q": query}) as response,
        ):
            response.raise_for_status()

            return AdonisGrandmothersQuery.model_validate_json(await response.read())

    async def book_cover(self, filename: str, size: Literal[100, 160, 200, 300] = 300):
        async with (
            self.cdn_semaphore,
            self.session.get(f"https://rezised-images.knhbt.cz/{size}x{size}/{filename}.webp") as response,
        ):
            response.raise_for_status()
            return await response.read()

    async def lead_create(self, photos: list[BytesIO], email: str, locale: str = "sk", file_type: str = "jpg"):
        async with self.adonis_semaphore:
            async with self.session.post(
                "https://bookbot.sk/adonis/v1/leads/create",
                json={
                    "email": email,
                    "locale": locale,
                },
            ) as response:
                response.raise_for_status()

                uuid: str = (await response.json())["id"]

            for index, photo in enumerate(photos, start=1):
                form = aiohttp.FormData()
                form.add_field("file", photo, filename=f"photo{index}.{file_type}")

                async with self.session.post(
                    f"https://bookbot.sk/ts-api-3003/supply-lead/{uuid}/image", data=form
                ) as response:
                    response.raise_for_status()

            async with self.session.post(
                f"https://bookbot.sk/adonis/v1/leads/{uuid}/submit", json={"language": locale}
            ) as response:
                response.raise_for_status()

            return uuid

    async def lead_status(self, lead_id: str):
        async with self.adonis_semaphore, self.session.get(f"https://bookbot.sk/adonis/v1/leads/{lead_id}") as response:
            response.raise_for_status()

            return AdonisLeadStatus.model_validate_json(await response.read())
