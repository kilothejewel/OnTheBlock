"""
Favorites (#30): GET/POST /me/favourites, PATCH/DELETE /me/favourites/{place_id}.
{place_id} is the catalogue place id, or the Google or Demo place ID of a
place that isn't in the catalogue. For accounts only.
"""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_account
from app.models.user import User
from app.schemas.favourite import FavouriteCreate, FavouriteOut, FavouriteUpdate
from app.services import favourites

router = APIRouter(prefix="/me/favourites", tags=["favourites"])


def _one(db: Session, user: User, place_id: str):
    favourite = favourites.find(db, user, place_id)
    if favourite is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="That place isn't in your Favorites.")
    return favourite


@router.get("", response_model=List[FavouriteOut])
def list_favourites(db: Session = Depends(get_db), user: User = Depends(require_account)):
    return favourites.views(db, user.favourites)


@router.post("", response_model=FavouriteOut, status_code=status.HTTP_201_CREATED)
def add_favourite(body: FavouriteCreate, db: Session = Depends(get_db), user: User = Depends(require_account)):
    try:
        favourite = favourites.add(db, user, body.place_id, body.google_place_id)
    except favourites.FavouriteError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    return favourites.views(db, [favourite])[0]


@router.patch("/{place_id}", response_model=FavouriteOut)
def update_favourite(place_id: str, body: FavouriteUpdate, db: Session = Depends(get_db), user: User = Depends(require_account)):
    favourite = favourites.update(db, _one(db, user, place_id), body.note, body.visited, fields=body.model_fields_set)
    return favourites.views(db, [favourite])[0]


@router.delete("/{place_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_favourite(place_id: str, db: Session = Depends(get_db), user: User = Depends(require_account)):
    favourites.remove(db, _one(db, user, place_id))
