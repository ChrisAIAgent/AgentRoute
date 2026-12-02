from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy import select

from app.db import get_db
from app.services.pagination import page
from app.models import Solution
from app.services.projects import get_project
from app.services import solutions, solution_edits
from app.services.audit import actor_name
from app.api.events import publish_project
from app.api.plan_collaboration import command, editing
from app.services.plan_collaboration import navigate
from app.schemas import BestInsert, AssignOptimize, RouteOptimize, StepsPatch, SwapRoute

router=APIRouter(prefix='/api')

@router.get('/projects/{pid}/solutions')
def history(pid:int,limit:int=Query(50,ge=1,le=500),offset:int=Query(0,ge=0),db=Depends(get_db)):
    get_project(db,pid)
    return page(db,Solution,select(Solution).where(Solution.project_id==pid).order_by(Solution.version_no.desc()),solutions.summary,limit,offset)

@router.get('/solutions/{sid}')
def read(sid:int,db=Depends(get_db)):
    return solutions.read_solution(db,sid)

@router.post('/solutions/{sid}/activate')
def activate(sid:int,request:Request,if_match:str|None=Header(None),db=Depends(get_db)):
    result=solution_edits.activate(db,sid,if_match)
    publish_project(request,result['project_id'])
    return result


@router.post('/solutions/{sid}/best-gap')
def best_gap(sid:int, data:BestInsert, request:Request, if_match:str|None=Header(None), db=Depends(get_db)):
    return solution_edits.best_gap(db, sid, data.visit_ids, data.driver_ids[0], if_match, command=command(request))


@router.patch('/solutions/{sid}/steps')
def move(sid:int,data:StepsPatch,request:Request,if_match:str|None=Header(None),db=Depends(get_db)):
    moves = [m.model_dump() for m in data.moves]
    drivers = [m.driver_id for m in data.moves if m.driver_id is not None]
    with editing(request, db, sid, if_match, drivers, [m.visit_id for m in data.moves]) as operation:
        result=solution_edits.move(db, sid, moves, if_match, optimize=data.optimize, command=operation,
                                   actor=actor_name(request))
    publish_project(request,result['project_id'])
    return result


@router.post('/solutions/{sid}/optimize-routes')
def optimize_routes(sid: int, data: RouteOptimize, request:Request, if_match: str | None = Header(None), db=Depends(get_db)):
    with editing(request, db, sid, if_match, data.driver_ids) as operation:
        result=solution_edits.optimize_selection(db, sid, data.driver_ids, if_match, command=operation,
                                                actor=actor_name(request))
    publish_project(request,result['project_id'])
    return result


@router.post('/solutions/{sid}/assign-and-optimize')
def assign_and_optimize(sid: int, data: AssignOptimize, request:Request, if_match: str | None = Header(None), db=Depends(get_db)):
    with editing(request, db, sid, if_match, data.driver_ids, data.visit_ids) as operation:
        result=solution_edits.optimize_selection(db, sid, data.driver_ids, if_match, visit_ids=data.visit_ids, command=operation,
                                                actor=actor_name(request))
    publish_project(request,result['project_id'])
    return result


@router.post('/solutions/{sid}/swap-route')
def swap_route(sid:int,data:SwapRoute,request:Request,if_match:str|None=Header(None),db=Depends(get_db)):
    with editing(request, db, sid, if_match, [data.driver_a,data.driver_b]) as operation:
        result=solution_edits.swap(db,sid,data.driver_a,data.driver_b,if_match,command=operation,actor=actor_name(request))
    publish_project(request,result['project_id'])
    return result


@router.post('/solutions/{sid}/force-schedule-all')
def force_schedule(sid:int,request:Request,if_match:str|None=Header(None),db=Depends(get_db)):
    result=solution_edits.force_schedule(db,sid,if_match,actor=actor_name(request))
    publish_project(request,result['project_id'])
    return result


@router.post('/solutions/{sid}/undo')
def undo(sid:int,request:Request,if_match:str|None=Header(None),db=Depends(get_db)):
    operation=command(request)
    result = (navigate(db, operation, sid, 'undo', if_match) if operation
              else solution_edits.navigate(db, sid, 'undo', if_match, actor=actor_name(request)))
    publish_project(request,result['project_id'])
    return result


@router.post('/solutions/{sid}/redo')
def redo(sid:int,request:Request,if_match:str|None=Header(None),db=Depends(get_db)):
    operation=command(request)
    result = (navigate(db, operation, sid, 'redo', if_match) if operation
              else solution_edits.navigate(db, sid, 'redo', if_match, actor=actor_name(request)))
    publish_project(request,result['project_id'])
    return result


@router.post('/solutions/{sid}/revert-to-solved')
def revert(sid:int,request:Request,if_match:str|None=Header(None),db=Depends(get_db)):
    result=solution_edits.navigate(db,sid,'revert-to-solved',if_match,actor=actor_name(request))
    publish_project(request,result['project_id'])
    return result
