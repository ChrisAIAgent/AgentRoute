import sqlite3

from fastapi import APIRouter, Request, Response

from app.errors import AppError
from app.services.dashboard_data import load_dashboard_data
from app.services.maintenance import database_path


router = APIRouter(prefix="/api")


@router.get("/dashboard-data")
def dashboard_data(request: Request, response: Response):
    path = database_path(request.app.state.engine)
    if path is None:
        raise AppError(503, "E_DASHBOARD_SOURCE_UNAVAILABLE", "看板只支持读取当前 SQLite 项目数据库。")
    try:
        scope = getattr(request.state, 'readonly_scope', None)
        data = load_dashboard_data(path, project_filter=scope.permits if scope else None)
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError) as exc:
        raise AppError(503, "E_DASHBOARD_READ_FAILED", "当前项目数据暂时无法读取，请稍后刷新。") from exc
    response.headers["Cache-Control"] = "no-store"
    return data
