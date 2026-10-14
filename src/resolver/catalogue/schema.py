"""Canonical product schema shared by every supplier."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class Supplier(StrEnum):
    LPD = "LPD"
    DEANTA = "Deanta"
    XL_JOINERY = "XL Joinery"


class CodeSource(StrEnum):
    SUPPLIER = "supplier"  # the supplier's own product code
    GENERATED = "generated"  # deterministic key built from attributes (no supplier code)


class Finish(StrEnum):
    PREFINISHED = "prefinished"
    PRIMED = "primed"
    UNFINISHED = "unfinished"
    LAMINATE = "laminate"


class Glazing(StrEnum):
    GLAZED = "glazed"
    UNGLAZED = "unglazed"  # has apertures, supplied without glass
    SOLID = "solid"


class DoorType(StrEnum):
    SINGLE = "single"
    PAIR = "pair"
    BIFOLD = "bifold"
    POCKET = "pocket"
    ROOM_DIVIDER = "room_divider"


class Product(BaseModel):
    """One orderable catalogue variant (a specific door in a specific size)."""

    model_config = ConfigDict(frozen=True, use_enum_values=True)

    code: str = Field(min_length=3)
    code_source: CodeSource
    supplier: Supplier
    title: str = Field(description="Official product name as published by the supplier")
    range_name: str = Field(description="Design/range, e.g. 'Mexicano', 'Vancouver 1L'")
    material: str | None = None  # oak, walnut, pine, ...
    colour: str | None = None  # white, grey, charcoal black, ...
    finish: Finish | None = None
    glazing: Glazing
    glass_type: str | None = None  # clear, obscure, etched, frosted
    door_type: DoorType
    fire_rating: int = Field(ge=0, description="Minutes; 0 = not fire rated")
    height_mm: int = Field(ge=1000, le=3000)
    width_mm: int = Field(ge=250, le=2500)
    thickness_mm: int | None = Field(default=None, ge=20, le=70)
    price_gbp: float | None = None
    source_url: str

    @property
    def size_label(self) -> str:
        thickness = f" x {self.thickness_mm}" if self.thickness_mm else ""
        return f"{self.height_mm} x {self.width_mm}{thickness} mm"

    @property
    def official_description(self) -> str:
        return f"{self.title} {self.size_label}"
