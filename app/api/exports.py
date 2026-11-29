import hashlib
import json
from typing import Literal
from urllib.parse import quote
from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from pydantic import BaseModel, Field
from app.db import get_db
from app.models import Solution
from app.services import engine_reviews, exporter
from app.services.matrix import coordinate_ok
from app.services.projects import serialize
from app.services.road_route import road_route
from app.errors import AppError

router = APIRouter(prefix='/api/projects')


@router.get('/{pid}/export/preview')
def preview(pid:int,db=Depends(get_db)):
    return exporter.preview(db,pid)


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
    if kind in ("solution", "all"):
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
    return {"geometry": road_route(points)["geometry"]}


@router.post("/{pid}/engine-reviews/{review_id}")
def submit_review(pid: int, review_id: str, data: ReviewSubmission, db=Depends(get_db)):
    return engine_reviews.submit(db, engine_reviews.get(db, pid, review_id),
                                 [entry.model_dump() for entry in data.entries])
