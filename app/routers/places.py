import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rate_limit import limiter
from app.core.security import get_actor
from app.models.user import User
from typing import List

from app.schemas.place import PlaceDetails, PlaceLive, PlacePage, PlacePhoto
from app.services import place_page
from app.services.places import MAX_DETAILS_IDS, PlacesError, places_service

log = logging.getLogger(__name__)

router = APIRouter(prefix="/places", tags=["places"])


@router.get("", response_model=List[PlaceDetails])
@limiter.limit("30/minute")
async def get_places(
    request: Request,
    response: Response,
    ids: str = Query(..., description="Comma-separated Google place IDs, up to 20"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_actor),
):
    """
    Display details for the places of a saved Plan or Saved places, in one
    request: name, address, location and types (Place Details Pro). No rating,
    hours or price; no photo (that's /places/{id}/photo, when a Stop is opened).
    Quota refused or Google down: our catalogue's name and Area instead.
    """
    place_ids = [i.strip() for i in ids.split(",") if i.strip()]
    if not place_ids:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Give at least one place ID.")
    if len(set(place_ids)) > MAX_DETAILS_IDS:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"At most {MAX_DETAILS_IDS} place IDs per request.")
    return await places_service.get_details(place_ids, db, pool="guests" if current_user.is_guest else "users")


@router.get("/{place_id}/photo", response_model=PlacePhoto)
@limiter.limit("120/minute")
async def get_place_photo(
    request: Request,
    response: Response,
    place_id: str,
    current_user: User = Depends(get_actor),
):
    """
    A place's main Google photo: a short-lived image URL plus the photographer
    credit Google requires us to show. 404 when the place has no photo (or the
    app is running on demo data). The API key never reaches the browser.
    """
    try:
        photo = await places_service.get_photo(place_id, pool="guests" if current_user.is_guest else "users")
    except PlacesError as e:
        log.warning("photo lookup failed", extra={"place_id": place_id, "error": str(e)})
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Couldn't load the photo.")
    if photo is None or not photo.get("url"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No photo for this place.")
    return photo


@router.get("/{key}", response_model=PlacePage)
@limiter.limit("60/minute")
def get_place_page(request: Request, response: Response, key: str, db: Session = Depends(get_db)):
    """
    A place's own page (#186): our catalogue's name, Area and category, and our
    per-person estimate. `key` is the catalogue id, or a Demo place's mock_ id.
    No Google call; open to everyone. 404 for an unknown or hidden place.
    """
    try:
        return place_page.page(db, key)
    except place_page.PlaceNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="We couldn't find that place.")


@router.get("/{key}/live", response_model=PlaceLive)
@limiter.limit("20/minute")
async def get_place_live(
    request: Request,
    response: Response,
    key: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_actor),
):
    """
    Today's hours and rating for a place, asked for on a tap (#186): one live
    check through the quota guard (#93), never stored. `confirmed` is false,
    with a reason, when Google isn't asked (Demo data, no match, quota) or the
    match turns out wrong or closed.
    """
    try:
        return await place_page.live(db, key, pool="guests" if current_user.is_guest else "users")
    except place_page.PlaceNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="We couldn't find that place.")
