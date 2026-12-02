import hashlib
import json
import re
from io import BytesIO
from datetime import date
from typing import Literal
from urllib.parse import quote
from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from pydantic import BaseModel, Field
from app import cities
from app.db import get_db
from app.models import Solution, Driver, Project
from sqlalchemy import func, select
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, Side
from app.services import engine_reviews, exporter
from app.services.matrix import coordinate_ok
from app.services.osrm_endpoint import endpoint_for_city
from app.services.projects import serialize, get_project
from app.services.road_route import road_route
from app.errors import AppError

router = APIRouter(prefix='/api/projects')


@router.get('/{pid}/export/preview')
def preview(pid:int,db=Depends(get_db)):
    return exporter.preview(db,pid)


def loading_order(project):
    name = project.name
    if re.search(r'第?一\s*车|(?<!\d)第?1\s*车', name):
        return 0
    if '远线' in name:
        return 1
    if '全部' in name:
        return 2
    return 3


@router.get('/{pid}/export/loading-sheet/projects')
def loading_sheet_projects(pid: int, request: Request, response: Response, db=Depends(get_db)):
    project = get_project(db, pid)
    city = cities.city_or_none(project.city_code)
    same_city = Project.city_code == project.city_code if project.city_code else Project.id == pid
    query = (select(Project.id, Project.name, func.count(Driver.id).label('driver_count'))
             .outerjoin(Driver, (Driver.project_id == Project.id) & (Driver.is_placeholder == 0))
             .where(same_city, Project.plan_date == project.plan_date)
             .group_by(Project.id).order_by(Project.id.desc()))
    if scope := getattr(request.state, 'readonly_scope', None):
        query = query.where(scope.filter())
    rows = sorted(db.execute(query), key=loading_order)
    response.headers['Cache-Control'] = 'no-store'
    return {'city': city['name_zh'] if city else project.city_code or '未归属城市', 'date': project.plan_date,
            'items': [dict(row._mapping) for row in rows]}


@router.get('/{pid}/export/loading-sheet')
def loading_sheet(pid: int, project_ids: str = '', db=Depends(get_db)):
    project = get_project(db, pid)
    try:
        ids = [int(value) for value in project_ids.split(',')] if project_ids else [pid]
    except ValueError:
        raise AppError(422, 'E_VALIDATION', '项目选择无效')
    if not ids or any(value <= 0 for value in ids) or len(ids) != len(set(ids)) or len(ids) > 100:
        raise AppError(422, 'E_VALIDATION', '请选择有效且不重复的项目')
    selected_projects = []
    for selected_id in ids:
        try:
            selected_projects.append(get_project(db, selected_id))
        except AppError as error:
            if error.code == 'E_NOT_FOUND':
                raise AppError(422, 'E_VALIDATION', '项目选择无效') from error
            raise
    drivers = []
    for selected in selected_projects:
        if selected.plan_date != project.plan_date:
            raise AppError(422, 'E_VALIDATION', '只能合并同一天的项目')
        if selected.id != pid and (not project.city_code or selected.city_code != project.city_code):
            raise AppError(422, 'E_VALIDATION', '只能合并同一城市的项目')
    for selected in sorted(selected_projects, key=loading_order):
        drivers.extend(db.scalars(select(Driver).where(
            Driver.project_id == selected.id, Driver.is_placeholder == 0
        ).order_by(Driver.seq, Driver.id)))
    workbook = Workbook()
    sheet = workbook.active
    sheet.merge_cells('A1:E1')
    day = date.fromisoformat(project.plan_date)
    sheet['F1'] = f'{day.month}.{day.day}'
    sheet.append(['出车时间', '顺序', '车牌号', '司机名', '车型'])
    sheet.row_dimensions[2].height = 28
    for column, width in {'A': 14, 'B': 9, 'C': 14, 'D': 21, 'E': 9}.items():
        sheet.column_dimensions[column].width = width
    line = Side(style='thin', color='000000')
    border = Border(left=line, right=line, top=line, bottom=line)
    for row in range(2, max(30, len(drivers)) + 4):
        for cells in sheet.iter_rows(min_row=row, max_row=row, min_col=1, max_col=5):
            for cell in cells:
                cell.border = border
                cell.alignment = Alignment(horizontal='center', vertical='center')
                if row == 2:
                    cell.font = Font(bold=True)
        if row >= 4:
            index = row - 3
            sheet.cell(row, 2, index)
            if index <= len(drivers):
                sheet.cell(row, 3, drivers[index - 1].plate or '')
                cell = sheet.cell(row, 4, drivers[index - 1].name)
                cell.data_type = 's'
    output = BytesIO()
    workbook.save(output)
    city = cities.city_or_none(project.city_code)
    prefix = city['name_en'] if city else ''
    name = f'{prefix}装车顺序_{project.plan_date}.xlsx'
    return Response(output.getvalue(), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': f"attachment; filename*=UTF-8''{quote(name)}", 'Cache-Control': 'no-store'})


@router.get('/{pid}/export/{kind}')
def download(pid: int, kind: Literal['solution','summary','all'], request: Request,
             background: BackgroundTasks, db=Depends(get_db)):
    prepared = exporter.export_data(db, pid)
    name,content,media = exporter.download(db,pid,kind,prepared=prepared)
    headers = {
        'Content-Disposition': f"attachment; filename*=UTF-8''{quote(name)}",
        'X-Dispatch-Export-Version': str(prepared[1]['project_version']),
        'Cache-Control': 'no-store',
    }
    if kind in ("solution", "all") and not getattr(request.state, 'readonly_scope', None):
        project, plan, tables = prepared
        saved = db.get(Solution, plan["id"])
        stored = json.loads(saved.options) if saved else {}
        snapshot = stored.get("_snapshot")
        if snapshot is not None:
            project_data = serialize(project)
            solution_bytes = content if kind == "solution" else exporter.encode(tables["solution"])
            review_id = engine_reviews.key_for(project_data, plan, hashlib.sha256(solution_bytes).hexdigest())
            headers["X-Dispatch-Engine-Review"] = review_id
            background.add_task(engine_reviews.capture, request.app.state.sessions, review_id,
                                project_data, plan, snapshot, stored.get("_engine_review_sources", {}))
    return Response(content, media_type=media, headers=headers)


class EngineRating(BaseModel):
    driver_id: int = Field(gt=0)
    rating: Literal["exact", "minor", "rebuild"] | None = None
    notes: str = Field(default="", max_length=1000)


class ReviewSubmission(BaseModel):
    entries: list[EngineRating] = Field(min_length=1, max_length=2000)


@router.get("/{pid}/engine-reviews/{review_id}")
def review(pid: int, review_id: str, response: Response, db=Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return engine_reviews.read(engine_reviews.get(db, pid, review_id))


@router.get("/{pid}/engine-reviews/{review_id}/road/{driver_id}/{view}")
def review_road(pid: int, review_id: str, driver_id: int, view: Literal["exported", "engine"],
                db=Depends(get_db)):
    routes = engine_reviews.read(engine_reviews.get(db, pid, review_id))["routes"]
    route = next((item for item in routes if item["driver_id"] == driver_id), None)
    if route is None:
        raise AppError(404, "E_NOT_FOUND", "司机不属于本次评审")
    selected = route["exported"] if view == "exported" else route["engine_route"]
    if not selected:
        return {"geometry": None}
    points = [selected["start"], *((s["lat"], s["lng"]) for s in selected["stops"]), selected["end"]]
    if not all(coordinate_ok(*point) for point in points):
        return {"geometry": None}
    return {"geometry": road_route(points, url=endpoint_for_city(get_project(db, pid).city_code))["geometry"]}


@router.post("/{pid}/engine-reviews/{review_id}")
def submit_review(pid: int, review_id: str, data: ReviewSubmission, db=Depends(get_db)):
    return engine_reviews.submit(db, engine_reviews.get(db, pid, review_id),
                                 [entry.model_dump() for entry in data.entries])
