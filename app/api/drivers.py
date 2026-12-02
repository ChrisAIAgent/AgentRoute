from fastapi import APIRouter, Depends, Query, Header, Request
from sqlalchemy import select

from app.db import get_db
from app.services import audit
from app.services.pagination import page
from app.models import Driver
from app.services.projects import get_project, serialize
from app.services.driver_roster import change_roster
from app.api.events import publish_project
from app.schemas import DriverCreate, DriverPatch, LockDrivers, DispatchPatch
from app.services import settings, dispatching
from app.services.driver_locations import missing_endpoints

router = APIRouter(prefix="/api")


@router.get('/projects/{pid}/dispatch')
def dispatch(pid:int,db=Depends(get_db)):
    return dispatching.read(db,pid)


@router.patch('/drivers/{did}/dispatch')
def dispatch_status(did:int,data:DispatchPatch,request:Request,if_match:str|None=Header(None),db=Depends(get_db)):
    result=dispatching.change(db,did,data.status,if_match, actor=audit.actor_name(request))
    publish_project(request,result['project_id'])
    return result

@router.patch('/drivers/{did}')
def patch(did:int,data:DriverPatch,request:Request,if_match:str|None=Header(None),db=Depends(get_db)):
    result=settings.driver_patch(db,did,data.model_dump(exclude_unset=True),if_match, actor=audit.actor_name(request))
    publish_project(request,result['project_id'])
    return result

@router.post('/projects/{pid}/drivers/lock')
def lock(pid:int,data:LockDrivers,request:Request,if_match:str|None=Header(None),db=Depends(get_db)):
    result=settings.lock(db,pid,data.driver_ids,data.locked,if_match, actor=audit.actor_name(request))
    publish_project(request,pid)
    return result

@router.get("/projects/{pid}/drivers")
def drivers(pid: int, limit:int=Query(50,ge=1,le=500),offset:int=Query(0,ge=0),db=Depends(get_db)):
    project = serialize(get_project(db, pid))

    def with_location_status(driver):
        item = serialize(driver)
        return {**item, 'location_issues': missing_endpoints(item, project)}

    return page(db,Driver,select(Driver).where(Driver.project_id == pid).order_by(Driver.seq),with_location_status,limit,offset)

@router.post('/projects/{pid}/drivers', status_code=201)
def create_driver(pid:int, data:DriverCreate, request:Request, if_match:str|None=Header(None), db=Depends(get_db)):
    result=change_roster(db, pid, if_match, values=data.model_dump(), actor=audit.actor_name(request))
    publish_project(request,pid)
    return result


@router.delete('/drivers/{did}')
def remove_driver(did:int, request:Request, if_match:str|None=Header(None), db=Depends(get_db)):
    result=change_roster(db, None, if_match, did=did, actor=audit.actor_name(request))
    publish_project(request,result['project_id'])
    return result
