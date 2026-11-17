from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.db import get_db
from app.services.pagination import page
from app.models import Driver
from app.services.projects import get_project, serialize

router = APIRouter(prefix="/api/projects")

@router.get("/{pid}/drivers")
def drivers(pid: int, limit:int=Query(50,ge=1,le=500),offset:int=Query(0,ge=0),db=Depends(get_db)):
    get_project(db, pid)
    return page(db,Driver,select(Driver).where(Driver.project_id == pid).order_by(Driver.seq),serialize,limit,offset)
