"""Project audit observations and bounded read-only replay."""
import json
from itertools import islice

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from typing import Literal

from app.db import get_db
from app.errors import AppError
from app.models import EngineReview, PlanEdit, TacRun
from app.services import audit
from app.services.projects import get_project
from app.services.shots import shot_index

router = APIRouter(prefix='/api')


class Point(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class Observation(BaseModel):
    kind: Literal['selection_preview', 'selection_clear', 'trip_open']
    solution_id: int | None = None
    version: int | None = None
    polygon: list[Point] = Field(default_factory=list, max_length=2000)
    center: Point | None = None
    zoom: float | None = Field(default=None, ge=0, le=25)
    selected_ids: list[int] = Field(default_factory=list, max_length=5000)
    hit_ids: list[int] | None = Field(default=None, max_length=5000)
    basemap: str | None = Field(default=None, max_length=80)


@router.post('/projects/{pid}/shadow-observations')
def observe(pid: int, data: Observation, request: Request, db=Depends(get_db)):
    from app.services.solution_edits import transaction

    with transaction(db):
        project = get_project(db, pid)
        if project.city_code != 'montreal':
            raise AppError(404, 'E_NOT_FOUND', '该城市未启用影子回放')
        if data.kind == 'selection_preview' and (
            (data.solution_id is not None and data.solution_id != project.active_solution_id)
            or (data.version is not None and data.version != project.version)
        ):
            raise AppError(409, 'E_VERSION_CONFLICT', '地图对应的方案已变化')
        state = audit.capture(db, project)
        event = audit.record_event(db, project, audit.actor_name(request), data.kind,
                                   before=state, after=state, delta={'map': data.model_dump()})
        db.flush()
        identity = event.id
    return {'id': identity}


def audit_item(row, include_delta=False):
    return dict(id=row.id, project_id=row.project_id, version=row.version, account=row.account,
                kind=row.kind, created_at=row.created_at, orphaned_at=row.orphaned_at,
                state=row.state, before_solution=row.before_solution, after_solution=row.after_solution,
                resources=json.loads(row.resources), has_delta=bool(row.delta),
                **({'delta': json.loads(row.delta) if row.delta else None} if include_delta else {}))


@router.get('/projects/{pid}/plan-edits')
def plan_edits(pid: int, response: Response, after_id: int = Query(0, ge=0),
               after_version: int | None = Query(None, ge=0), through_id: int | None = Query(None, ge=0),
               kind: str | None = Query(None, max_length=80), limit: int = Query(50, ge=1, le=200),
               include: Literal['delta', ''] = '', db=Depends(get_db)):
    get_project(db, pid)
    filters = [PlanEdit.project_id == pid, PlanEdit.id > after_id]
    if after_version is not None:
        filters.append(PlanEdit.version > after_version)
    if through_id is not None:
        filters.append(PlanEdit.id <= through_id)
    if kind is not None:
        filters.append(PlanEdit.kind == kind)
    rows = list(db.scalars(select(PlanEdit).where(*filters).order_by(PlanEdit.id).limit(limit + 1)))
    response.headers['Cache-Control'] = 'no-store'
    return {'items': [audit_item(row, include == 'delta') for row in rows[:limit]],
            'next_after_id': rows[min(limit,len(rows)) - 1].id if rows else after_id,
            'has_more': len(rows) > limit}


@router.get('/projects/{pid}/timeline')
def timeline(pid: int, response: Response, date: str | None = Query(None, pattern=r'^\d{4}-\d{2}-\d{2}$'),
             after: str | None = Query(None, max_length=160), limit: int = Query(200, ge=1, le=500),
             db=Depends(get_db)):
    project = get_project(db, pid)
    response.headers['Cache-Control'] = 'no-store'
    if date and project.plan_date != date:
        return {'items': [], 'next_after': after, 'has_more': False}
    shots = shot_index(db, pid)

    def item(at, source, kind, identity, **data):
        return dict(seq_key=f'{at}|{source}|{identity}', at=at, source=source, kind=kind, **data)

    def recent(table):
        query = select(table).where(table.project_id == pid)
        if after:
            query = query.where(table.created_at >= after.split('|', 1)[0])
        return db.scalars(query.order_by(table.created_at, table.id))

    def feed(rows, encode):
        entries = (encode(row) for row in rows)
        return list(islice((entry for entry in entries if not after or entry['seq_key'] > after), limit + 1))

    edits = feed(recent(PlanEdit), lambda r: item(r.created_at, 'plan_edit', r.kind, f'{r.id:020}',
                 id=r.id, actor=r.account, version=r.version, solution_before=r.before_solution,
                 solution_after=r.after_solution, orphaned_at=r.orphaned_at,
                 targets=json.loads(r.resources), summary=r.state, shots=shots.get(('edit',r.id), [])))
    reviews = feed(recent(EngineReview), lambda r: item(r.created_at, 'engine_review', 'export_review', r.id,
                   review_id=r.id, summary='submitted' if r.submitted_at else 'captured',
                   shots=shots.get(('review',r.id), [])))
    runs = feed(recent(TacRun), lambda r: item(r.created_at, 'tac_run', 'tac_run', r.id,
                id=r.id, summary=r.state, solution_after=r.solution_id))
    rows = sorted(edits + reviews + runs, key=lambda row: row['seq_key'])
    visible = rows[:limit]
    return {'items': visible, 'next_after': visible[-1]['seq_key'] if visible else after,
            'has_more': len(rows) > limit}
