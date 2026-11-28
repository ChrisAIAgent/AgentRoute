import json
from datetime import date
from typing import Literal
from urllib.parse import quote
from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from pydantic import BaseModel
from app.db import get_db
from app.errors import AppError
from app.models import Solution, timestamp
from app.services import exporter, route_snapshots
from app.services.projects import get_project, serialize

router = APIRouter(prefix='/api/projects')


@router.get('/{pid}/export/preview')
def preview(pid:int,db=Depends(get_db)):
    return exporter.preview(db,pid)


@router.get('/{pid}/export/observations')
def project_export_observations(pid: int, db=Depends(get_db)):
    project = get_project(db, pid)
    return route_snapshots.daily_summary(db, project.plan_date, project_id=pid)


@router.get('/{pid}/export/{kind}')
def download(pid: int, kind: Literal['solution','summary','all'], request: Request,
             background: BackgroundTasks, db=Depends(get_db)):
    prepared = exporter.export_data(db, pid)
    name,content,media = exporter.download(db,pid,kind,prepared=prepared)
    if kind in ('solution', 'all'):
        project, plan, _ = prepared
        stored = db.get(Solution, plan['id'])
        snapshot = json.loads(stored.options).get('_snapshot') if stored else None
        background.add_task(route_snapshots.record_download, request.app.state.sessions, serialize(project), plan,
                            snapshot, timestamp())
    return Response(content, media_type=media, headers={
        'Content-Disposition': f"attachment; filename*=UTF-8''{quote(name)}",
        'X-Dispatch-Export-Version': str(prepared[1]['project_version']),
        'Cache-Control': 'no-store',
    })


class RouteFeedback(BaseModel):
    reason: Literal['window', 'corridor', 'temporary_exception', 'custom', 'skip']


@router.get('/export-observations/{day}')
def export_observations(day: date, db=Depends(get_db)):
    return route_snapshots.daily_summary(db, day.isoformat())


@router.get('/{pid}/export/feedback/{version}')
def feedback(pid: int, version: int, db=Depends(get_db)):
    return route_snapshots.feedback(db, get_project(db, pid), version)


@router.patch('/{pid}/export/feedback/{version}/{driver_id}')
def confirm(pid: int, version: int, driver_id: int, data: RouteFeedback, db=Depends(get_db)):
    if not route_snapshots.confirm(db, get_project(db, pid), driver_id, version, data.reason):
        raise AppError(409, 'E_VERSION_CONFLICT', '该导出记录已更新，请刷新')
    return {'ok': True}
