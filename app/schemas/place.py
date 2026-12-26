from typing import List, Literal, Optional

from pydantic import BaseModel


class PlaceDetails(BaseModel):
    """
    What a saved Plan or place shows for a place ID (#29). From Google when
    `source` is "google"; otherwise from our catalogue ("catalogue") or Demo
    data ("demo"), with `details_available` false when Google wasn't asked.
    """

    google_place_id: str
    name: Optional[str] = None
    address: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    types: List[str] = []
    maps_url: Optional[str] = None
    area: Optional[str] = None  # Area slug from our catalogue
    source: Literal["google", "catalogue", "demo", "unknown"]
    details_available: bool


class PlacePhoto(BaseModel):
    url: str
    attribution: Optional[str] = None  # photographer's name, shown with the photo
    attribution_url: Optional[str] = None


class PlacePage(BaseModel):
    """
    A place's own page (#186): our catalogue's fields and our price estimate,
    never Google's. Hours and rating come from `PlaceLive`, only when asked.
    """

    key: str  # what /places/{key} takes: the catalogue id, or a Demo place's mock_ id
    place_id: Optional[int] = None  # the catalogue place; none for Demo places
    google_place_id: Optional[str] = None  # set when matched: only these can be checked live
    name: str
    city: str
    city_name: str
    area: Optional[str] = None
    area_name: Optional[str] = None
    address: str  # the Area and city, e.g. "Sea Point, Cape Town"
    category: Optional[str] = None  # a Discover feed category key, e.g. "coffee"
    types: List[str] = []
    interests: List[str] = []
    price_min: Optional[int] = None  # per person, in `currency`, from our cost model
    price_max: Optional[int] = None
    price_basis: Optional[str] = None  # how the estimate was made, e.g. "venue_menu", "category_band"
    currency: str
    why_go: Optional[str] = None  # written copy with its credit, once the admin editor (#179) can add it
    why_go_credit: Optional[str] = None
    cover_url: Optional[str] = None  # admin cover or experience photo (#179, #185); else the web draws one
    website: Optional[str] = None  # from the open data catalogue
    maps_url: str
    featured: bool = False
    demo: bool = False


class PlaceLive(BaseModel):
    """What Google says right now about a place (#93), asked for on a tap. Never stored."""

    confirmed: bool
    reason: Optional[Literal["no_key", "not_matched", "quota", "cap", "error", "wrong_match", "closed"]] = None
    open_now: Optional[bool] = None
    hours: List[str] = []  # Google's weekday lines, e.g. "Monday: 7:00 AM – 4:00 PM"
    rating: Optional[float] = None
    user_rating_count: Optional[int] = None
    phone: Optional[str] = None
    website: Optional[str] = None
    maps_url: Optional[str] = None  # Google Maps link, shown with the attribution
