"""Read-only catalog of curated Bishkek/Chuy places."""
from typing import List

from fastapi import APIRouter, Depends, Response

import models
import schemas
from dependencies import get_current_user
from places import catalog_records

router = APIRouter(prefix="/geo", tags=["geo"])


@router.get("/places", response_model=List[schemas.PlaceOut])
def list_places(
    response: Response,
    _current_user: models.User = Depends(get_current_user),
) -> List[schemas.PlaceOut]:
    """Return every catalog place; the frontend uses it for both address input and hubs."""
    response.headers["Cache-Control"] = "private, max-age=3600"
    return catalog_records()
