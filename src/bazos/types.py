from typing import Any, Literal

from pydantic import BaseModel, Field, TypeAdapter


class BazosAdvertInfo(BaseModel):
    id: int
    from_: str = Field(alias="from")  # from is a reserved keyword
    title: str
    price_formatted: str
    currency: str
    topped: bool
    image_thumbnail: str
    image_thumbnail_width: int
    image_thumbnail_height: int
    favourite: bool
    url: str
    views: int


"""
[
  {
    "id": "196606899",
    "from": "2026-10-18 08:42:23",
    "title": "Tibor Huszár: Letokruhy večnosti, Izrael – zamurovaná kniha",
    "price_formatted": "3 €",
    "currency": "EUR",
    "image_thumbnail": "https://www.bazos.sk/img/1m/899/196606899.jpg",
    "locality": "Bratislava",
    "topped": "false",
    "image_thumbnail_width": "350",
    "image_thumbnail_height": "263",
    "favourite": "false",
    "url": "https://knihy.bazos.sk/inzerat/196606899/tibor-huszar-letokruhy-vecnosti-izrael-zamurovana-kniha.php",
    "views": "211"
  },
]
"""


class BazosAdvert(BazosAdvertInfo):
    status: Literal["active"] | str
    description: str
    price: str  # number or "V texte", etc.
    price_type: str
    name: str
    phone: int
    phone_id: int | None = None
    email_id: int | None = None
    zip_code: str
    locality: str
    latitude: float
    longitude: float
    category: Any
    top_possible: bool
    top_total: int
    top_limit: int
    topped_for_days: str
    action_possible: bool
    section: Any
    images: list[str]
    user_ads_count: int
    user_reviews_count: int


"""
{
  "id": "197270642",
  "from": "Sat, 07 Nov 2026 11:56:53 +0100",
  "status": "active",
  "topped": false,
  "title": "Hudobný život",
  "description": "Predám noviny Hudobný život z rokov 1986 až 1989. Cca 20 ks.",
  "price_formatted": "10 €",
  "currency": "EUR",
  "price": "10",
  "price_type": "EXACT",
  "name": "Vladislav",
  "phone": "+42",
  "phone_id": "16318446",
  "email_id": "16077597",
  "zip_code": "841 02",
  "locality": "Bratislava",
  "latitude": "48.191896",
  "longitude": "17.034519",
  "category": {
    "id": "367",
    "title": "Časopisy",
    "url": "casopisy"
  },
  "url": "https://knihy.bazos.sk/inzerat/197270642/hudobny-zivot.php",
  "top_possible": "true",
  "top_total": "0",
  "top_limit": "21",
  "topped_for_days": "",
  "action_possible": "false",
  "views": "137",
  "section": {
    "id": "KN",
    "title": "Knihy",
    "url": "knihy",
    "image": "https://www.bazos.sk/obrazky/api/knihy.png"
  },
  "images": [
    "https://www.bazos.sk/img/1/642/197270642.jpg"
  ],
  "image_thumbnail": "https://www.bazos.sk/img/1/642/197270642.jpg",
  "image_thumbnail_width": "1200",
  "image_thumbnail_height": "900",
  "favourite": "false",
  "user_ads_count": "9",
  "user_reviews_count": "0"
}
"""

BazosSearchResults = TypeAdapter(list[BazosAdvertInfo])
