"""Version the active plan alongside a change to its driver roster."""
import json
from sqlalchemy import func, select
from app.errors import AppError
from app.services import audit
from app.models import Driver, Solution
from app.services import solution_edits as edits
from app.services.manual_plan import recompute
from app.services.projects import claim_version, get_project, serialize
from app.services.settings import unavailable


def change_roster(db, pid, header, *, values=None, did=None, actor="local"):
    with edits.transaction(db):
        if did is not None:
            driver = db.get(Driver, did)
            if driver is None:
                raise AppError(404, 'E_NOT_FOUND', '司机不存在')
            pid = driver.project_id
        project = get_project(db, pid)
        if unavailable(db, project):
            raise AppError(409, 'SETTINGS_CANNOT_BE_CHANGED', '求解中或已派单，不能更改司机')
        before = audit.capture(db, project)
        claim_version(db, pid, header)
        deleted_driver = None
        if values is not None:
            seq = db.scalar(select(func.max(Driver.seq)).where(Driver.project_id == pid)) or 0
            values['start_address'] = values['start_address'].strip()
            driver = Driver(**values, project_id=pid, person_key=values['name'], seq=seq + 1)
            db.add(driver)
        else:
            deleted_driver = driver
            item = serialize(driver)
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
            retained = {d['id']:d for d in current['drivers']}
            if values is not None:
                departure = driver.shift_start
                retained[driver.id] = {'steps': [
                    dict(visit_id=None, stop_number=0, seq=0, arrival_min=departure,
                         start_min=departure, finish_min=None, idle_min=0, distance_m=0.0, load=None),
                    dict(visit_id=None, stop_number=999, seq=1, arrival_min=departure,
                         start_min=departure, finish_min=None, idle_min=0, distance_m=0.0, load=None),
                ]}
            plan = recompute(snapshot, orders, departures, list(pending.values()), current['metrics']['solver_version'],
                             retained=retained)
            edits.append_version(db, active, snapshot, stored, plan)
            solution_id = project.active_solution_id
        else:
            solution_id = None
        edits.purge_input_history(db, pid, driver_ids={did} if did is not None else (), keep_solution_id=solution_id)
        if deleted_driver is not None:
            db.delete(deleted_driver)
        db.flush()
        audit.record_input(db, project, actor, 'driver_add' if values is not None else 'driver_delete',
                           before, driver=serialize(driver) if values is not None else item)
        return {'item':serialize(driver) if values is not None else item, 'version':project.version, 'project_id':pid}
