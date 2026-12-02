from fastapi import APIRouter

from app import cities

router = APIRouter(prefix="/api/geo")


@router.get("/provinces")
def provinces():
    return cities.provinces_payload()
