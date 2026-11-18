from fastapi import APIRouter, Depends, Query, Header
from sqlalchemy import select

from app.db import get_db
from app.services.pagination import page
from app.models import Driver
from app.services.projects import get_project, serialize
from app.services.driver_roster import change_roster
from app.schemas import DriverCreate, DriverPatch, LockDrivers, DispatchPatch
from app.services import settings, dispatching

router = APIRouter(prefix="/api")


@router.get('/projects/{pid}/dispatch')
def dispatch(pid:int,db=Depends(get_db)):
    return dispatching.read(db,pid)


@router.patch('/drivers/{did}/dispatch')
def dispatch_status(did:int,data:DispatchPatch,if_match:str|None=Header(None),db=Depends(get_db)):
    return dispatching.change(db,did,data.status,if_match)

@router.patch('/drivers/{did}')
def patch(did:int,data:DriverPatch,if_match:str|None=Header(None),db=Depends(get_db)):
    return settings.driver_patch(db,did,data.model_dump(exclude_unset=True),if_match)

@router.post('/projects/{pid}/drivers/lock')
def lock(pid:int,data:LockDrivers,if_match:str|None=Header(None),db=Depends(get_db)):
    return settings.lock(db,pid,data.driver_ids,data.locked,if_match)

@router.get("/projects/{pid}/drivers")
def drivers(pid: int, limit:int=Query(50,ge=1,le=500),offset:int=Query(0,ge=0),db=Depends(get_db)):
    get_project(db, pid)
    return page(db,Driver,select(Driver).where(Driver.archived == 0, Driver.project_id == pid).order_by(Driver.seq),serialize,limit,offset)

@router.post('/projects/{pid}/drivers', status_code=201)
def create_driver(pid:int, data:DriverCreate, if_match:str|None=Header(None), db=Depends(get_db)):
    return change_roster(db, pid, if_match, values=data.model_dump())


@router.delete('/drivers/{did}')
def remove_driver(did:int, if_match:str|None=Header(None), db=Depends(get_db)):
    return change_roster(db, None, if_match, did=did)
