"""
/hotspots: the old saved-places routes, kept as an alias of Favorites
(/me/favourites, #30) while clients move over. Deprecated.
"""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_account
from app.models.user import User
from app.routers.favourites import add_favourite, list_favourites
from app.schemas.favourite import FavouriteCreate, FavouriteOut
from app.services import favourites

router = APIRouter(prefix="/hotspots", tags=["hotspots"], deprecated=True)


@router.post("/", response_model=FavouriteOut, status_code=status.HTTP_201_CREATED)
def save_hotspot(body: FavouriteCreate, db: Session = Depends(get_db), user: User = Depends(require_account)):
    return add_favourite(body, db, user)


@router.get("/", response_model=List[FavouriteOut])
def list_saved_hotspots(db: Session = Depends(get_db), user: User = Depends(require_account)):
    return list_favourites(db, user)


@router.delete("/{google_place_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_saved_hotspot(google_place_id: str, db: Session = Depends(get_db), user: User = Depends(require_account)):
    favourite = favourites.find(db, user, google_place_id)
    if favourite is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hotspot not found")
    favourites.remove(db, favourite)
