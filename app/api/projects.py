from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy import select

from app.db import get_db
from app.models import Project
from app.schemas import ProjectCreate, ProjectPatch, Duplicate
from app.services import projects

router = APIRouter(prefix="/api/projects")

@router.get("")
def list_projects(db=Depends(get_db)):
    return [projects.detail(db, p) for p in db.scalars(select(Project).order_by(Project.id.desc()))]

@router.post("", status_code=201)
def create(data: ProjectCreate, db=Depends(get_db)):
    return projects.create_project(db, data.model_dump(mode="json"))

@router.get("/{pid}")
def read(pid: int, db=Depends(get_db)):
    return projects.detail(db, projects.get_project(db, pid))

@router.patch("/{pid}")
def patch(pid: int, data: ProjectPatch, if_match: str | None = Header(None), db=Depends(get_db)):
    return projects.patch_project(db, pid, data.model_dump(mode="json", exclude_unset=True), if_match)

@router.delete("/{pid}", status_code=204)
def delete(pid: int, if_match: str | None = Header(None), db=Depends(get_db)):
    projects.delete_project(db, pid, if_match)
    return Response(status_code=204)

@router.post("/{pid}/duplicate", status_code=201)
def duplicate(pid: int, data: Duplicate, db=Depends(get_db)):
    return projects.duplicate_project(db, pid, data.name)
