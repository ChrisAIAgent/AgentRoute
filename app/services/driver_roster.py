"""Version the active plan alongside a change to its driver roster."""
import json
from sqlalchemy import func, select
from app.errors import AppError
from app.models import Driver, Solution
from app.services import solution_edits as edits
from app.services.manual_plan import recompute
from app.services.projects import claim_version, get_project, serialize
from app.services.settings import unavailable
from app.services.driver_locations import missing_endpoints, uses_project_depot


def change_roster(db, pid, header, *, values=None, did=None):
    with edits.transaction(db):
        if did is not None:
            driver = db.get(Driver, did)
            if driver is None or driver.archived:
                raise AppError(404, 'E_NOT_FOUND', '司机不存在')
            pid = driver.project_id
        project = get_project(db, pid)
        if unavailable(db, project):
            raise AppError(409, 'SETTINGS_CANNOT_BE_CHANGED', '求解中或已派单，不能更改司机')
        claim_version(db, pid, header)
        if values is not None:
            seq = db.scalar(select(func.max(Driver.seq)).where(Driver.project_id == pid)) or 0
            values['start_address'] = values['start_address'].strip()
            missing = missing_endpoints(values, serialize(project))
            if missing:
                hint = '，或在设置里填写项目仓库' if uses_project_depot(values) else ''
                raise AppError(422, 'E_DRIVER_LOCATION', f'请填写有效的发车纬度和经度{hint}')
            driver = Driver(**values, project_id=pid, person_key=values['name'], seq=seq + 1)
            db.add(driver)
        else:
            driver.archived = 1
        db.flush()
        active = db.get(Solution, project.active_solution_id) if project.active_solution_id else None
        if active:
            current = edits.complete(db, active)
            orders, departures, pending = edits.route_state(current)
            stored = json.loads(active.options)
            snapshot = stored['_snapshot']
            if values is not None:
                snapshot['drivers'].append(serialize(driver))
                orders[driver.id] = []
            else:
                snapshot['drivers'] = [d for d in snapshot['drivers'] if d['id'] != did]
                for pos, vid in enumerate(orders.pop(did, [])):
                    pending[vid] = dict(visit_id=vid, reason='manual', detail=dict(from_driver_id=did, previous_position=pos))
            plan = recompute(snapshot, orders, departures, list(pending.values()), current['metrics']['solver_version'],
                             retained={d['id']:d for d in current['drivers']})
            edits.append_version(db, active, snapshot, stored, plan)
        return {'item':serialize(driver), 'version':project.version, 'project_id':pid}
