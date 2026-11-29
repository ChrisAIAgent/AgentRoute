"""Plan presence, temporary route locks and guards for project-wide writes."""
import re
from contextlib import contextmanager

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from app.db import get_db
from app.errors import AppError
from app.models import Driver, Solution, Visit
from app.schemas import StrictModel
from app.services import plan_collaboration as collab, solution_edits
from app.services.projects import get_project

router = APIRouter(prefix='/api/projects')


class Lease(StrictModel):
    driver_ids: list[int] = Field(default_factory=list, max_length=500)
    visit_ids: list[int] = Field(default_factory=list, max_length=4000)


def command(request):
    return collab.PlanCommand(request) if request.app.state.plan_collaboration else None


@contextmanager
def editing(request, db, sid, header, drivers=(), visits=()):
    operation = command(request)
    if not operation:
        yield None
        return
    project, _, _, keys = operation.active(db,sid,header,drivers,visits)
    pid = project.id
    # Reserve the range while the engine warms its road matrix without a SQL write lock.
    with operation.store.reserve(pid,operation.actor,keys):
        db.rollback()
        yield operation


def status(store, db, pid, actor):
    return {'enabled':True, **store.view(pid, actor),
            'can_undo':collab.history(db,pid,actor[0],'applied') is not None,
            'can_redo':collab.history(db,pid,actor[0],'undone') is not None}


@router.get('/{pid}/collaboration')
def presence(pid: int, request: Request, db=Depends(get_db)):
    store = request.app.state.plan_collaboration
    if not store:
        return {'enabled':False}
    get_project(db,pid)
    return status(store,db,pid,collab.actor_for(request))


@router.put('/{pid}/collaboration')
def heartbeat(pid: int, request: Request, data: Lease | None = None, db=Depends(get_db)):
    store = request.app.state.plan_collaboration
    if not store:
        return {'enabled':False}
    project = get_project(db,pid)
    actor = collab.actor_for(request)
    keys = None
    if data is not None:
        keys = set()
        if data.driver_ids or data.visit_ids:
            collab.require_idle(db,pid)
            row = solution_edits.require_solution(db,project.active_solution_id)
            solution_edits.claim_active(db,row,str(project.version),check_only=True)
            keys = collab.move_resources(solution_edits.complete(db,row),data.driver_ids,data.visit_ids)
    store.heartbeat(pid,actor,keys)
    return status(store,db,pid,actor)


@router.delete('/{pid}/collaboration', status_code=204)
def leave(pid: int, request: Request):
    store = request.app.state.plan_collaboration
    if store:
        store.leave(pid,collab.actor_for(request))


def global_write(request, path):
    match = re.fullmatch(r'/api/(projects|drivers|visits|solutions)/(\d+)(?:/(.*))?', path)
    if not match:
        return None
    kind, key, action = match.groups()
    if kind=='solutions':
        if action in {'steps','best-gap','optimize-routes','assign-and-optimize','swap-route','undo','redo'}:
            return None
        if action in {'activate','revert-to-solved'}:
            raise AppError(409,'E_PLAN_HISTORY','协作模式下请使用当前账号的撤销和恢复')
    if kind=='projects':
        if action=='collaboration' or action in {'agent-activity','duplicate','imports/preview'} or (action or '').startswith('engine-reviews/'):
            return None
        return int(key)
    with request.app.state.sessions() as db:
        row = db.get({'drivers':Driver,'visits':Visit,'solutions':Solution}[kind],int(key))
        return row.project_id if row else None
