from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field, model_validator

PLACE_ID_PATTERN = r"^[A-Za-z0-9_-]{10,300}$"


class FavouriteCreate(BaseModel):
    """Heart a place (#30): its catalogue id, or a Google or Demo place ID. Other fields are ignored."""

    place_id: Optional[int] = None
    google_place_id: Optional[str] = Field(None, pattern=PLACE_ID_PATTERN)

    @model_validator(mode="after")
    def one_id(self):
        if self.place_id is None and not self.google_place_id:
            raise ValueError("Give a place_id or a google_place_id.")
        return self


class FavouriteUpdate(BaseModel):
    note: Optional[str] = Field(None, max_length=500)
    visited: Optional[bool] = None  # "Been here"


class FavouriteOut(BaseModel):
    """A Favorite with what our catalogue (or the Demo data) knows about it: no Google fields."""

    id: int
    place_id: Optional[int] = None
    google_place_id: Optional[str] = None
    city: Optional[str] = None
    note: Optional[str] = None
    visited: bool = False
    unmatched: bool = False  # an old saved place whose Google ID matched no catalogue place
    created_at: datetime
    name: Optional[str] = None  # empty when only Google knows it: fill it in from GET /places
    area: Optional[str] = None
    address: Optional[str] = None  # the Area and city, e.g. "Sea Point, Cape Town"
    types: str = ""
    interests: List[str] = []
    price_level: Optional[int] = None  # Demo places only
    price_min: Optional[int] = None  # our per-person estimate, from app/data/costs (catalogue places)
    price_max: Optional[int] = None
    currency: Optional[str] = None
    maps_url: Optional[str] = None
    demo: bool = False
