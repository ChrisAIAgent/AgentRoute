import json

from fastapi import APIRouter, Depends, File, Form, Header, Request, UploadFile

from app.db import get_db
from app.errors import AppError
from app.schemas import ImportCommit
from app.services import importer
from app.services.projects import get_project

router = APIRouter(prefix="/api/projects/{pid}/imports")

@router.post("/preview", status_code=202)
async def preview(pid: int, request: Request, kind: str = Form(...), file: UploadFile = File(...),
                  mapping: str | None = Form(None), db=Depends(get_db)):
    get_project(db, pid)
    try:
        mapping_data = json.loads(mapping) if mapping is not None else None
    except ValueError:
        raise AppError(422, "E_VALIDATION", "列映射不是合法 JSON")
    content = await file.read(20 * 1024 * 1024 + 1)
    await file.close()
    if len(content) > 20 * 1024 * 1024:
        raise AppError(413, "FILE_TOO_LARGE", "文件超过 20 MB，请拆分后上传")
    store = request.app.state.imports
    key = importer.start_preview(db, store, pid, kind, file.filename or "", content, mapping_data)
    return {"import_id": key}

@router.get("/{key}")
def status(pid: int, key: str, request: Request, db=Depends(get_db)):
    get_project(db, pid)
    return request.app.state.imports.snapshot(pid, key)

@router.post("/commit")
def commit(pid: int, data: ImportCommit, request: Request, if_match: str | None = Header(None),
           idempotency_key: str | None = Header(None), db=Depends(get_db)):
    return request.app.state.idempotency.execute(idempotency_key,f'{pid}:imports/commit',
        {'body':data.model_dump(mode='json'),'if_match':if_match},200,
        lambda: importer.commit(db, request.app.state.imports, pid, data.import_id, if_match))
