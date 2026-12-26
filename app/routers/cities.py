from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.cities import CITIES, visible_cities
from app.core.database import get_db
from app.core.rate_limit import limiter
from app.schemas.feed import Feed
from app.services import feed as feed_service
from app.services.areas import areas_for
from app.services.places import places_service

FeedCategoryKey = Literal[feed_service.CATEGORY_KEYS]  # type: ignore[valid-type]

router = APIRouter(prefix="/cities", tags=["cities"])


class CityOut(BaseModel):
    slug: str
    name: str
    province: str
    country_code: str
    currency: str
    status: str  # "live" or "beta"
    aliases: List[str]  # other names the search box matches, e.g. "Jozi"


@router.get("", response_model=List[CityOut])
def list_cities() -> List[CityOut]:
    """
    The cities that take new Plans, for the web and mobile pickers: South
    African cities first (live, then beta), then international ones. Hidden
    cities are left out. Open to everyone.
    """
    return [
        CityOut(
            slug=c.slug, name=c.name, province=c.province, country_code=c.country_code,
            currency=c.currency, status=c.launch_status, aliases=list(c.aliases),
        )
        for c in visible_cities()
    ]


class AreaOut(BaseModel):
    slug: str
    name: str
    lat: float
    lng: float
    radius_m: int
    walk_friendly: bool
    night_safe: bool
    aliases: List[str]
    reviewed: bool


@router.get("/{slug}/areas", response_model=List[AreaOut])
def list_areas(slug: str) -> List[AreaOut]:
    """
    A city's Areas, for picking where a Plan stays (GLOSSARY: Area). 404 for a
    city that isn't in the registry or isn't open for planning. Open to everyone.
    """
    city = CITIES.get(slug)
    if city is None or not city.visible:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="We don't plan in that city yet.")
    return [
        AreaOut(slug=a.slug, name=a.name, lat=a.lat, lng=a.lng, radius_m=a.radius_m, walk_friendly=a.walk_friendly,
                night_safe=a.night_safe, aliases=list(a.aliases), reviewed=a.reviewed)
        for a in areas_for(slug)
    ]


@router.get("/{slug}/feed", response_model=Feed)
@limiter.limit("60/minute")
def city_feed(
    request: Request,
    response: Response,
    slug: str,
    category: Optional[FeedCategoryKey] = None,
    cursor: Optional[str] = Query(None, max_length=200),
    limit: int = Query(feed_service.PAGE, ge=1, le=feed_service.MAX_PAGE),
    db: Session = Depends(get_db),
) -> Feed:
    """
    The Discover feed (#190): the city's places as tiles, best first and mixed
    across categories, a page at a time. Pass `next_cursor` back as `cursor` for
    the next page. Hidden places never appear. No Google call; open to everyone.
    Without a Google key it shows the city's Demo places (`demo: true`).
    """
    city = CITIES.get(slug)
    if city is None or not city.visible:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="We don't plan in that city yet.")
    try:
        return feed_service.feed(db, city, category=category, cursor=cursor, limit=limit, demo=not places_service.live)
    except feed_service.BadCursor as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
