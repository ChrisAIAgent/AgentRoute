from fastapi import APIRouter, Depends, Header, Response, Query, Request
from sqlalchemy import select
from typing import Literal
from pydantic import Field

from app.db import get_db
from app.services import audit
from app.services.pagination import page
from app.models import Project
from app import cities
from app.schemas import ProjectCreate, ProjectPatch, Duplicate, StrictModel
from app.services import projects
from app.services import settings
from app.api.events import publish_project
from app.schemas import ProjectSettings

router = APIRouter(prefix="/api/projects")

@router.get('/{pid}/settings')
def read_settings(pid:int,db=Depends(get_db)):
    return settings.read(db,pid)

@router.patch('/{pid}/settings')
def patch_settings(pid:int,data:ProjectSettings,request:Request,if_match:str|None=Header(None),db=Depends(get_db)):
    result=settings.patch(db,pid,data.model_dump(exclude_unset=True),if_match, actor=audit.actor_name(request))
    publish_project(request,pid)
    return result

@router.get("")
def list_projects(request: Request, limit:int=Query(50,ge=1,le=500),offset:int=Query(0,ge=0),city:str|None=Query(None),db=Depends(get_db)):
    query=select(Project).order_by(Project.id.desc())
    scope = getattr(request.state, 'readonly_scope', None)
    if scope:
        query = query.where(scope.filter())
    if city is not None:
        query=query.where(Project.city_code==cities.require_city(city)["code"])
    return page(db,Project,query,lambda p:projects.detail(db,p),limit,offset)

@router.post("", status_code=201)
def create(data: ProjectCreate, db=Depends(get_db)):
    return projects.create_project(db, data.model_dump(mode="json", exclude_unset=True))

@router.get("/{pid}")
def read(pid: int, request: Request, db=Depends(get_db)):
    result = projects.detail(db, projects.get_project(db, pid))
    result["agent_activity"] = request.app.state.agent_activity.get(pid)
    return result


class AgentActivity(StrictModel):
    phase: Literal["preparing", "assigning", "optimizing", "completed", "paused"]
    driver: str = Field(default="", max_length=120)
    batch: int = Field(default=0, ge=0)
    batches: int = Field(default=0, ge=0)
    note: str = Field(default="", max_length=200)


@router.put("/{pid}/agent-activity")
def report_agent_activity(pid: int, data: AgentActivity, request: Request, db=Depends(get_db)):
    projects.get_project(db, pid)
    activity = data.model_dump()
    request.app.state.agent_activity[pid] = activity
    publish_project(request, pid)
    return activity

@router.patch("/{pid}")
def patch(pid: int, data: ProjectPatch, request:Request, if_match: str | None = Header(None), db=Depends(get_db)):
    result=projects.patch_project(db, pid, data.model_dump(mode="json", exclude_unset=True), if_match, actor=audit.actor_name(request))
    publish_project(request,pid)
    return result

@router.delete("/{pid}", status_code=204)
def delete(pid: int, request:Request, if_match: str | None = Header(None), db=Depends(get_db)):
    projects.delete_project(db, pid, if_match)
    publish_project(request,pid)
    return Response(status_code=204)

@router.post("/{pid}/duplicate", status_code=201)
def duplicate(pid: int, data: Duplicate, db=Depends(get_db)):
    return projects.duplicate_project(db, pid, data.name)
