"""
Remembers processed Bazos adverts in store.json, keyed by the advert ID from the URL
(the URL slug follows the title, so the ID is the stable part).

    store = Store.load()
    if url not in store: ...
    store.mark(advert, "skipped", note=match.comment, plan=advert_plan)
    store.save()
"""

import os
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from .bazos import BazosAdvert, BazosClient
from .consts import STORE_FILE
from .plan import AdvertPlan

Status = Literal["denied", "skipped", "profitable"]


class SeenAdvert(BaseModel):
    url: str
    status: Status
    seen_at: datetime
    title: str
    cost: float | None = None
    profit_min: float | None = None
    note: str = ""


class Store(BaseModel):
    adverts: dict[int, SeenAdvert] = Field(default_factory=dict)

    def __contains__(self, advert_url: str) -> bool:
        return BazosClient.get_id(advert_url) in self.adverts

    def __len__(self) -> int:
        return len(self.adverts)

    def mark(self, advert: BazosAdvert, status: Status, *, note: str = "", plan: AdvertPlan | None = None):
        """Records a processed advert. Adverts without a URL (built by hand) are ignored."""
        if advert.url is None:
            return

        self.adverts[advert.id] = SeenAdvert(
            url=advert.url,
            status=status,
            seen_at=datetime.now(),
            title=advert.title,
            cost=plan.cost if plan else None,
            profit_min=plan.profit if plan else None,
            note=note,
        )

    @classmethod
    def load(cls, path: str | Path = STORE_FILE) -> "Store":
        path = Path(path)
        if not path.exists():
            return cls()

        return cls.model_validate_json(path.read_text("utf-8"))

    def save(self, path: str | Path = STORE_FILE):
        """Atomic: writes a temp file and renames it, so an interrupted save can't corrupt the store."""
        path = Path(path)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(self.model_dump_json(indent=2, exclude_none=True), "utf-8")
        os.replace(temporary, path)
