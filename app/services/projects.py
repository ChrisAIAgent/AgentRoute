import json

from sqlalchemy import select, update, func

from app.errors import AppError
from app.models import Project, Driver, Visit, Solution, ColumnConfig, timestamp

DEFAULT_COLUMNS = [
    "Driver Name", "Driver Phone", "Stop Number", "Visit Name", "Address", "Street",
    "City", "State", "Zip code", "Latitude", "Longitude", "Time window start",
    "Time window end", "Arrive at", "Start at", "Finish by", "Duration", "Idle time",
    "Distance(km)", "Load", "Phone", "Email", "Types", "Notes", "Notes 2", "Photo Url",
    "赠品", "大小件数量", "联系ID", "合并订单号", "支付方式",
]


def get_project(db, pid):
    project = db.get(Project, pid)
    if project is None:
        raise AppError(404, "E_NOT_FOUND", "项目不存在，请返回项目列表")
    return project


def serialize(entity):
    result = {c.name: getattr(entity, c.name) for c in entity.__table__.columns}
    if "custom_notes" in result:
        result["custom_notes"] = json.loads(result["custom_notes"])
    return result


def detail(db, project):
    result = serialize(project)
    result["visit_count"] = db.scalar(select(func.count()).select_from(Visit).where(Visit.project_id == project.id, Visit.archived == 0))
    result["driver_count"] = db.scalar(select(func.count()).select_from(Driver).where(Driver.archived == 0, Driver.project_id == project.id))
    solution=db.get(Solution,project.active_solution_id) if project.active_solution_id else None
    result["current_solution"] = solution.id if solution else None
    result["status"] = solution.status if solution else "draft"
    result['read_only'] = bool(db.scalar(select(Driver.id).where(Driver.archived == 0, Driver.project_id == project.id, Driver.dispatch_status == 'DISPATCHED')))
    return result


def create_project(db, data):
    project = Project(**data)
    db.add(project)
    db.flush()
    for seq, label in enumerate(DEFAULT_COLUMNS):
        db.add(ColumnConfig(project_id=project.id, kind="base" if seq < 26 else "custom",
                            key=label, label=label, seq=seq, enabled=1))
    db.commit()
    return detail(db, project)


def expected_version(header):
    if header is None:
        raise AppError(428, "VERSION_REQUIRED", "缺少 If-Match，请刷新后重试")
    try:
        return int(header.strip('"'))
    except ValueError:
        raise AppError(422, "E_VALIDATION", "If-Match 必须为项目版本整数")


def claim_version(db, pid, header, *, check_only=False):
    project = get_project(db, pid)
    expected = expected_version(header)
    if check_only:
        if project.version != expected:
            raise AppError(409, "VERSION_CONFLICT", "方案已被其他窗口修改，请刷新")
        return
    result = db.execute(update(Project).where(Project.id == pid, Project.version == expected)
                        .values(version=Project.version + 1, updated_at=timestamp()))
    if result.rowcount != 1:
        db.rollback()
        raise AppError(409, "VERSION_CONFLICT", "数据已被其他窗口修改，已刷新")


def patch_project(db, pid, data, header):
    claim_version(db, pid, header)
    project = get_project(db, pid)
    for key, value in data.items():
        if value is None:
            raise AppError(422, "E_VALIDATION", f"{key} 不可为空")
        setattr(project, key, value)
    db.commit()
    return detail(db, project)


def delete_project(db, pid, header):
    claim_version(db, pid, header)
    db.delete(get_project(db, pid))
    db.commit()


def duplicate_project(db, pid, name):
    source = get_project(db, pid)
    data = serialize(source)
    for key in ("id", "version", "created_at", "updated_at", "active_solution_id"):
        data.pop(key)
    copy = Project(**{**data, "name": name, "version": 0})
    db.add(copy)
    db.flush()
    for model in (Driver, Visit, ColumnConfig):
        for row in db.scalars(select(model).where(model.project_id == pid)):
            values = {c.name: getattr(row, c.name) for c in model.__table__.columns if c.name != "id"}
            db.add(model(**{**values, "project_id": copy.id}))
    db.commit()
    return detail(db, copy)
