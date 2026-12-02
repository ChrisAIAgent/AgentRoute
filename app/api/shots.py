from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.db import get_db
from app.errors import AppError
from app.models import AuditShot, PlanEdit
from app.services import engine_reviews, shots
from app.services.projects import get_project

router = APIRouter(prefix='/api/projects')


@router.post('/{pid}/shots', status_code=201)
def upload(pid: int, request: Request, file: UploadFile = File(...),
           review_id: str | None = Form(None, max_length=64),
           plan_edit_id: int | None = Form(None, gt=0),
           milestone: str = Form('export', min_length=1, max_length=40),
           slot: str = Form('route_canvas', min_length=1, max_length=40), db=Depends(get_db)):
    # At least one verified parent is required, including for manually captured shots.
    from app.services.solution_edits import transaction

    engine = request.app.state.engine
    folder = shots.directory(engine)
    with transaction(db):
        get_project(db, pid)
        if review_id:
            engine_reviews.get(db, pid, review_id)
        if plan_edit_id is not None:
            row = db.get(PlanEdit, plan_edit_id)
            if not row or row.project_id != pid:
                raise AppError(404, 'E_NOT_FOUND', '审计事件不属于此项目')
        if not review_id and plan_edit_id is None:
            raise AppError(422, 'E_SHOT_PARENT', '请选择评审或审计事件')
        try:
            body = file.file.read(shots.MAX_SHOT + 1)
        finally:
            file.file.close()
        # save commits outside the transaction context's normal exit.
        result = shots.save(db, folder, pid, body, file.content_type,
                            review_id=review_id, plan_edit_id=plan_edit_id, milestone=milestone, slot=slot)
    if request.app.state.maintenance:
        request.app.state.maintenance.clean_shots(request.app.state.sessions)
    return result


@router.get('/{pid}/shots')
def list_shots(pid: int, response: Response, review_id: str | None = None,
               plan_edit_id: int | None = None, limit: int = Query(50, ge=1, le=200), db=Depends(get_db)):
    get_project(db, pid)
    response.headers['Cache-Control'] = 'no-store'
    query = select(AuditShot).where(AuditShot.project_id == pid)
    if review_id:
        query = query.where(AuditShot.review_id == review_id)
    if plan_edit_id:
        query = query.where(AuditShot.plan_edit_id == plan_edit_id)
    rows = db.scalars(query.order_by(AuditShot.created_at.desc(), AuditShot.id).limit(limit))
    return {'items': [shots.describe(row) for row in rows]}


@router.get('/{pid}/shots/{shot_id}')
def read(pid: int, shot_id: str, request: Request, response: Response, raw: bool = False, db=Depends(get_db)):
    get_project(db, pid)
    row = db.get(AuditShot, shot_id)
    if not row or row.project_id != pid:
        raise AppError(404, 'E_NOT_FOUND', '截图不存在')
    response.headers['Cache-Control'] = 'no-store'
    if not raw:
        return shots.describe(row)
    path = shots.path_for(shots.directory(request.app.state.engine), row.file_path)
    if not path.is_file():
        raise AppError(404, 'E_NOT_FOUND', '截图文件已清理')
    return FileResponse(path, media_type=row.content_type, headers={'Cache-Control': 'no-store'})
