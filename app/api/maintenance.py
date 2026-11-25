from fastapi import APIRouter, Request, Response

from app.errors import AppError

router = APIRouter(prefix='/api/maintenance', tags=['maintenance'])


@router.get('/diagnostics')
def diagnostics(request: Request):
    storage = request.app.state.maintenance
    if storage is None:
        raise AppError(404, 'E_NOT_FOUND', '此数据库没有磁盘诊断记录')
    return Response(storage.diagnostic(request.app.version), media_type='application/zip',
                    headers={'Content-Disposition': 'attachment; filename="ChrisDispatch-diagnostics.zip"'})
