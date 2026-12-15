"""
GET /discover?city=&q=&area= (#128): search our places catalogue. No Google
call, so guests can search too. Without a Google key the app runs on Demo
data, and Discover searches the city's Demo places (labelled).
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.core.cities import PlannableCity, get_city
from app.core.database import get_db
from app.core.rate_limit import limiter
from app.core.security import get_actor
from app.models.user import User
from app.schemas.discover import DiscoverPlace
from app.services.discover import search_catalogue, search_demo
from app.services.places import places_service

router = APIRouter(prefix="/discover", tags=["discover"])


@router.get("", response_model=List[DiscoverPlace])
@limiter.limit("30/minute")
def discover(
    request: Request,
    response: Response,
    city: PlannableCity = "cape-town",
    q: str = Query(..., min_length=1, max_length=120),
    area: Optional[str] = Query(None, max_length=60),
    db: Session = Depends(get_db),
    actor: User = Depends(get_actor),
) -> List[DiscoverPlace]:
    found = get_city(city)
    if not places_service.live:
        return search_demo(found, q)
    return search_catalogue(db, found, q, area=area)
