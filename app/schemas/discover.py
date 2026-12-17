from typing import List, Optional

from pydantic import BaseModel


class DiscoverPlace(BaseModel):
    """A Discover result (#128): our catalogue's fields only, no Google data."""

    place_id: Optional[int] = None  # the catalogue place; none for Demo places
    google_place_id: Optional[str] = None  # set when matched (#120): only these can be saved to Favorites
    name: str
    address: str  # the Area and city, e.g. "Sea Point, Cape Town"
    area: Optional[str] = None
    types: str = ""
    interests: List[str] = []
    price_level: Optional[int] = None  # Demo places only
    maps_url: str
    demo: bool = False
