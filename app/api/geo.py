from fastapi import APIRouter, Depends

from app import cities
from app.db import get_db
from app.schemas import CitySettings
from app.services import city_settings

router = APIRouter(prefix="/api/geo")


@router.get("/provinces")
def provinces():
    return cities.provinces_payload()


@router.get('/cities/{code}/settings')
def get_city_settings(code: str, db=Depends(get_db)):
    return city_settings.read(db, code)


@router.put('/cities/{code}/settings')
def save_city_settings(code: str, data: CitySettings, db=Depends(get_db)):
    return city_settings.save(db, code, data)
