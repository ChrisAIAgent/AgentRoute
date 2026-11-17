from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.db import get_db
from app.models import Driver
from app.services.projects import get_project, serialize

router = APIRouter(prefix="/api/projects")

@router.get("/{pid}/drivers")
def drivers(pid: int, db=Depends(get_db)):
    get_project(db, pid)
    return [serialize(d) for d in db.scalars(select(Driver).where(Driver.project_id == pid).order_by(Driver.seq))]
