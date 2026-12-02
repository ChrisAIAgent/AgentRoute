from sqlalchemy import select
from app.errors import AppError
from app.services import audit
from app.models import Driver, timestamp
from app.services.projects import get_project, claim_version
from app.services.solutions import read_solution


def read(db, pid):
    project = get_project(db, pid)
    plan = read_solution(db, project.active_solution_id) if project.active_solution_id else None
    counts = {d['id']:d['number_of_stops'] for d in plan['drivers']} if plan else {}
    drivers = list(db.scalars(select(Driver).where(Driver.project_id == pid).order_by(Driver.seq, Driver.id)))
    items = [{'driver_id':d.id, 'name':d.name, 'stops':counts.get(d.id, 0),
              'status':d.dispatch_status, 'phone':d.phone, 'updated_at':d.dispatch_updated_at} for d in drivers]
    return {'items':items, 'total':len(items), 'limit':len(items), 'offset':0, 'version':project.version}


def change(db, did, status, header, *, actor="local"):
    driver = db.get(Driver, did)
    if driver is None:
        raise AppError(404, 'E_NOT_FOUND', '司机不存在')
    pid = driver.project_id
    project = get_project(db, pid)
    before = audit.capture(db, project)
    previous = driver.dispatch_status
    claim_version(db, pid, header)
    driver.dispatch_status = status
    driver.dispatch_updated_at = timestamp()
    audit.record_input(db, project, actor, 'dispatch', before, driver_id=did,
                       changes={'dispatch_status': [previous, status]})
    db.commit()
    result = read(db, pid)
    result['project_id'] = pid
    return result
