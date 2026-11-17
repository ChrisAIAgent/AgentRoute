from app.errors import AppError
from app.models import Visit
from app.services.projects import claim_version, serialize, get_project


def patch_visit(db, vid, data, header):
    visit = db.get(Visit, vid)
    if visit is None:
        raise AppError(404, "E_NOT_FOUND", "停点不存在，请刷新列表")
    claim_version(db, visit.project_id, header)
    for key, value in data.items():
        setattr(visit, key, value)
    if visit.tw_start is not None and visit.tw_end is not None and visit.tw_start > visit.tw_end:
        raise AppError(422, "E_VALIDATION", "时间窗起点晚于终点，请修正")
    visit.geocode_state = "manual" if visit.lat is not None and visit.lng is not None else "pending"
    db.commit()
    return {"item": serialize(visit), "version": get_project(db, visit.project_id).version}
