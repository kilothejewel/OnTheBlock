from app.schemas.hotspot import HotspotBase, HotspotCreate, HotspotResponse
from app.schemas.itinerary import ItineraryBase, ItineraryResponse, PlanSave
from app.schemas.user import Token, UserCreate, UserLogin, UserResponse

__all__ = [
    "HotspotBase",
    "HotspotCreate",
    "HotspotResponse",
    "ItineraryBase",
    "ItineraryResponse",
    "PlanSave",
    "Token",
    "UserCreate",
    "UserLogin",
    "UserResponse",
]
