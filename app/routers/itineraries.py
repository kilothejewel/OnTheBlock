"""
History (Trips): Plans saved from the chat (#101), and older Plans from the
retired form planner (#118), which stay readable.
"""

import logging
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_account
from app.models.itinerary import Itinerary
from app.models.user import User
from app.schemas.itinerary import ItineraryResponse, PlanSave
from app.services.history import PlanNotFound, save_plan

log = logging.getLogger(__name__)

router = APIRouter(prefix="/itineraries", tags=["itineraries"])

@router.post("/", response_model=ItineraryResponse, status_code=status.HTTP_201_CREATED,
             responses={200: {"model": ItineraryResponse, "description": "This Plan version was already saved"},
                        404: {"description": "No such Plan version in your chats"},
                        410: {"description": "The old shape, with items"}})
def save_itinerary(
    body: PlanSave,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_account),
):
    """Save a chat's Plan to History by its Plan version id (#101). Accounts only."""
    try:
        trip, created = save_plan(db, current_user, body.plan_version_id, body.title)
    except PlanNotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found")
    if not created:
        response.status_code = status.HTTP_200_OK
    return trip


@router.get("/", response_model=List[ItineraryResponse])
def list_saved_itineraries(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    List all itineraries saved by the current authenticated user.
    """
    return db.query(Itinerary).filter(Itinerary.user_id == current_user.id).order_by(Itinerary.created_at.desc()).all()

@router.get("/{itinerary_id}", response_model=ItineraryResponse)
def get_itinerary_details(
    itinerary_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Retrieve details of a specific saved itinerary.
    """
    itinerary = db.query(Itinerary).filter(
        Itinerary.id == itinerary_id, 
        Itinerary.user_id == current_user.id
    ).first()
    
    if not itinerary:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Itinerary not found or unauthorized to view"
        )
    return itinerary

@router.delete("/{itinerary_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_itinerary(
    itinerary_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Delete a saved itinerary.
    """
    itinerary = db.query(Itinerary).filter(
        Itinerary.id == itinerary_id, 
        Itinerary.user_id == current_user.id
    ).first()
    
    if not itinerary:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Itinerary not found or unauthorized to delete"
        )
    
    db.delete(itinerary)
    db.commit()
    return
