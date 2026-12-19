from functools import cached_property
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, TypeAdapter

from .languages import LANGUAGES


class AdonisCategory(BaseModel):
    id: int
    name: str


class AdonisAuthor(BaseModel):
    id: int
    name: str


class AdonisGrandmother(BaseModel):
    all_books_new: bool
    authors_id: int
    authors_name: str
    average_rating: int
    rating_count: int
    is_highlighted_rating: bool
    books_count: int
    grandmothers_id: int
    grandmothers_title: str
    highlight_flags: str
    highlight_id: int
    highlight_image_id: int
    highlight_mother_id: int
    highlight_price: int
    highlight_price_eur: int
    highlight_price_pln: int
    isbn: str
    is_in_stock: bool
    is_in_collection: bool
    is_in_custom_list: bool
    is_in_reading_log: bool
    is_in_watchdog: bool
    is_in_wishlist: bool
    language_ids: list[int]
    publisher: str
    state: int
    status: int
    analytics_category_path: list[AdonisCategory]

    def languages_str(self):
        return ", ".join(LANGUAGES.get(language_id, "Other") for language_id in self.language_ids)


class AdonisPagination(BaseModel):
    page: int
    total: int
    per_page: int
    first_page: int
    last_page: int


class AdonisGrandmothersQuery(BaseModel):
    pagination: AdonisPagination
    items: list[AdonisGrandmother]


class AdonisImage(BaseModel):
    type: str
    file: str


class AdonisBuyBackPriceRange(BaseModel):
    currency: str
    min: float | int = Field(description=r"normal 60% buyback min price")
    max: float | int = Field(description=r"normal 60% buyback max price")

    @property
    def min_selling_price(self):
        assert self.currency == "EUR"
        return (self.min + 1.19) / 0.6

    @property
    def max_selling_price(self):
        assert self.currency == "EUR"
        return (self.max + 1.19) / 0.6

    @property
    def min_buyback_discount_price(self):
        return self.min_selling_price * 0.8 - 1.19

    @property
    def max_buyback_discount_price(self):
        return self.max_selling_price * 0.8 - 1.19


class AdonisBuyBack(BaseModel):
    wanted: bool | None
    expectedPriceRange: AdonisBuyBackPriceRange | None


class AdonisVariantProduct(BaseModel):
    type: Literal["grandmother", "mother", "book"]
    id: str
    grandmotherId: int


class AdonisMotherVariantMother(BaseModel):
    id: str
    title: str
    publisher: str
    inWatchdog: bool
    bindingId: int | None = None
    year: str | None = None
    isbn13: str | None = None
    isbn10: str | None = None
    pageCount: int | None = None


class AdonisGrandmotherVariantGrandmother(BaseModel):
    id: str
    languageIds: list[int]

    def languages_str(self):
        return ", ".join(LANGUAGES.get(language_id, "Other") for language_id in self.languageIds)


class AdonisGrandmotherVariant(BaseModel):
    selected: bool
    isInStock: bool
    inStockCount: int
    product: AdonisVariantProduct
    grandmother: AdonisGrandmotherVariantGrandmother


class AdonisMotherVariant(BaseModel):
    image: AdonisImage | None = None
    selected: bool
    isInStock: bool
    inStockCount: int
    mother: AdonisMotherVariantMother
    product: AdonisVariantProduct


class AdonisVariants(BaseModel):
    grandmother: list[AdonisGrandmotherVariant]
    mother: list[AdonisMotherVariant]
    state: Any | None = None  # not present in m473297


class AdonisMotherGrandmother(BaseModel):
    id: str
    greatGrandmother: Any
    languageIds: list[int]

    inWatchdog: bool
    inWishlist: bool
    inCustomList: bool
    inCollection: bool
    inReadingLog: bool


class AdonisMother(BaseModel):
    id: str
    type: Literal["mother"]
    images: list[AdonisImage]
    bindingId: int | None = None
    annotation: str
    isbn: str
    isbn10: str | None = None
    isbn13: str | None = None
    publisher: str
    title: str
    year: str
    series: str
    pageCount: int | None = None
    reviews: Any
    grandmother: AdonisMotherGrandmother
    edges: Any
    categoryPath: Any
    categoryTrails: Any
    analyticsCategoryPath: list[AdonisCategory]
    inStock: bool
    inWatchdog: bool
    authors: list[AdonisAuthor]
    tags: list[Any]
    buyBack: AdonisBuyBack

    def authors_str(self):
        return ", ".join(author.name for author in self.authors)

    def is_in_watchdog(self):
        return self.inWatchdog or self.grandmother.inWatchdog


class AdonisDetailMother(BaseModel):
    type: Literal["mother"]
    product: AdonisMother
    variants: AdonisVariants

    def mother(self) -> AdonisMother:
        return self.product

    @cached_property
    def buyback(self) -> AdonisBuyBack:
        return self.product.buyBack


class AdonisDetailBookProduct(BaseModel):
    type: Literal["book"]
    id: str
    priceX100: int
    inStock: bool
    images: list[AdonisImage]
    stateId: int
    flags: Any
    mother: AdonisMother
    edges: Any


class AdonisDetailBook(BaseModel):
    type: Literal["book"]
    product: AdonisDetailBookProduct
    variants: AdonisVariants

    def mother(self) -> AdonisMother:
        return self.product.mother

    @cached_property
    def buyback(self) -> AdonisBuyBack:
        if self.product.mother.buyBack.wanted:
            return self.product.mother.buyBack

        guessed_price = self.product.priceX100 / 100 * 0.6 - 1.19

        return AdonisBuyBack(
            wanted=None,
            expectedPriceRange=AdonisBuyBackPriceRange(
                currency="EUR",
                max=guessed_price,
                min=guessed_price,
            ),
        )


AdonisDetailType = AdonisDetailBook | AdonisDetailMother
AdonisDetail: TypeAdapter[AdonisDetailType] = TypeAdapter(Annotated[AdonisDetailType, Field(discriminator="type")])


class AdonisCustomer(BaseModel):
    id: int
    name: str
    currency: str
    phone: str


class AdonisLead(BaseModel):
    id: str
    email: str
    status: Literal["accepted", "photo", "denied"]


class AdonisLeadStatus(BaseModel):
    customer: AdonisCustomer
    lead: AdonisLead
