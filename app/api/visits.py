from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy import select, func, or_

from app.db import get_db
from app.services import audit
from app.models import Visit
from app.schemas import VisitPatch, VisitsBulkDelete
from app.services.projects import get_project, serialize
from app.services.visits import patch_visit, delete_visit, delete_visits
from app.api.events import publish_project

router = APIRouter(prefix="/api")

@router.get("/projects/{pid}/visits")
def visits(pid: int, limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
           q: str = "", db=Depends(get_db)):
    get_project(db, pid)
    filters = [Visit.project_id == pid]
    if q:
        filters.append(or_(Visit.name.contains(q, autoescape=True), Visit.address.contains(q, autoescape=True)))
    total = db.scalar(select(func.count()).select_from(Visit).where(*filters))
    rows = db.scalars(select(Visit).where(*filters).order_by(Visit.id).offset(offset).limit(limit))
    return {"items": [serialize(v) for v in rows], "total": total, "limit": limit, "offset": offset}

@router.patch("/visits/{vid}")
def patch(vid: int, data: VisitPatch, request:Request, if_match: str | None = Header(None), db=Depends(get_db)):
    result=patch_visit(db, vid, data.model_dump(exclude_unset=True), if_match, actor=audit.actor_name(request))
    publish_project(request,result['project_id'])
    return result

@router.delete('/visits/{vid}')
def delete(vid: int, request:Request, if_match: str | None = Header(None), db=Depends(get_db)):
    result=delete_visit(db, vid, if_match, actor=audit.actor_name(request))
    publish_project(request,result['project_id'])
    return result

@router.post('/projects/{pid}/visits/bulk-delete')
def bulk_delete(pid: int, data: VisitsBulkDelete, request: Request, if_match: str | None = Header(None), db=Depends(get_db)):
    result = delete_visits(db, pid, data.visit_ids, if_match, actor=audit.actor_name(request))
    publish_project(request, pid)
    return result
