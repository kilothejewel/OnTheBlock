from typing import List, Optional

from pydantic import BaseModel


class FeedCategory(BaseModel):
    key: str  # e.g. "coffee"; the `category` query value
    label: str  # e.g. "Coffee"


class FeedTile(BaseModel):
    """One Discover tile (#190): our catalogue's fields only, no Google data."""

    place_id: Optional[int] = None  # the catalogue place; none for Demo places
    google_place_id: Optional[str] = None
    name: str
    address: str  # the Area and city, e.g. "Sea Point, Cape Town"
    area: Optional[str] = None
    category: str  # a FeedCategory key
    types: str = ""
    interests: List[str] = []
    featured: bool = False  # shown on a tall tile
    cover_url: Optional[str] = None  # an admin cover or experience photo once those land (#179, #185); else the web draws one
    price_level: Optional[int] = None  # Demo places only
    maps_url: str
    demo: bool = False


class Feed(BaseModel):
    tiles: List[FeedTile]
    next_cursor: Optional[str] = None  # pass back as `cursor` for the next page; none at the end
    categories: List[FeedCategory]
    demo: bool = False
