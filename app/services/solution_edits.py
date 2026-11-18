"""Only owner of solution writes and version transactions."""
import json
from contextlib import contextmanager
from sqlalchemy import select, delete, func
from app.errors import AppError
from app.models import Solution, Step
from app.services.projects import claim_version, get_project
from app.services.manual_plan import recompute


@contextmanager
def transaction(db):
    with db.begin():
        # Acquire the SQLite writer before reads, so stale snapshots become 409s.
        db.connection().exec_driver_sql('BEGIN IMMEDIATE')
        yield


def require_solution(db, sid):
    row = db.get(Solution, sid)
    if row is None:
        raise AppError(404, 'E_NOT_FOUND', '方案不存在，请重新打开项目')
    return row


def claim_active(db, row, header):
    claim_version(db, row.project_id, header)
    project = get_project(db, row.project_id)
    from app.models import Driver
    if db.scalar(select(Driver.id).where(Driver.project_id == project.id, Driver.dispatch_status == 'DISPATCHED')):
        raise AppError(409, 'E_READ_ONLY', '方案已派单，请先在 Dispatch 撤回派单状态')
    if project.active_solution_id != row.id:
        raise AppError(409, 'E_VERSION_CONFLICT', '方案已被其他窗口修改')
    return project


def truncate(db, pid, number):
    db.execute(delete(Solution).where(Solution.project_id == pid, Solution.version_no > number))


def prune(db, pid, current_id):
    rows = list(db.scalars(select(Solution).where(Solution.project_id == pid).order_by(Solution.version_no)))
    solved = [r for r in rows if r.status == 'solved']
    edited = [r for r in rows if r.status == 'edited']
    keep = {r.id for r in edited[-20:]}
    keep.add(current_id)
    if solved:
        keep.update((solved[0].id, solved[-1].id))
    for row in rows:
        if row.id not in keep:
            db.delete(row)
    db.flush()


def persist(db, snapshot, options, plan, number, status, identity):
    placeholders={d['id'] for d in snapshot['drivers'] if d.get('is_placeholder')}
    if any(d['id'] in placeholders and d['number_of_stops'] for d in plan['drivers']):
        raise AppError(422, 'E_VALIDATION', '占位司机不能分配停点')
    row = Solution(id=identity, project_id=snapshot['project']['id'], version_no=number, status=status, solver='ortools',
                   options=json.dumps({**options, '_snapshot':snapshot, '_timeline':plan['timeline'], '_warnings':plan['warnings']}),
                   metrics=json.dumps(plan['metrics']), unserved=json.dumps(plan['unserved']), fingerprint=plan['fingerprint'])
    db.add(row)
    db.flush()
    db.execute(Step.__table__.insert(), [dict(solution_id=row.id, driver_id=d['id'], **s)
                                       for d in plan['drivers'] for s in d['steps']])
    get_project(db, row.project_id).active_solution_id = row.id
    db.flush()
    prune(db, row.project_id, row.id)
    return row


def save_plan(db, snapshot, options, plan, *, commit=True):
    """Worker owns its existing job+solution transaction when commit=False."""
    pid, version = snapshot['project']['id'], snapshot['project']['version']
    try:
        claim_version(db, pid, str(version))
    except AppError as exc:
        if exc.status in (404, 409):
            raise AppError(409, 'E_INPUT_CHANGED', '求解期间输入已变化，未保存，请重试', {'input_version':version})
        raise
    project = get_project(db, pid)
    active = db.get(Solution, project.active_solution_id) if project.active_solution_id else None
    identity = (db.scalar(select(func.max(Solution.id))) or 0)+1
    number = active.version_no+1 if active else 1
    if active:
        truncate(db, pid, active.version_no)
    row = persist(db, snapshot, options, plan, number, 'solved', identity)
    if commit:
        db.commit()
    return dict(solution_id=row.id, version=version+1, fingerprint=row.fingerprint)


def complete(db, row):
    from app.services.solutions import read_solution
    return read_solution(db, row.id)


def move(db, sid, moves, header):
    with transaction(db):
        row = require_solution(db, sid)
        project = claim_active(db, row, header)
        current = complete(db, row)
        stored = json.loads(row.options)
        snapshot = stored['_snapshot']
        orders = {d['id']:[s['visit_id'] for s in d['steps'] if s['visit_id'] is not None] for d in current['drivers']}
        departures = {d['id']:d['steps'][0]['arrival_min'] for d in current['drivers'] if d['steps']}
        remaining = {u['visit_id']:{k:v for k,v in u.items() if k != 'visit'} for u in current['unserved']}
        ids = {v['id'] for v in snapshot['visits']}
        for item in moves:
            vid, target = item['visit_id'], item['driver_id']
            if vid not in ids or (target is not None and target not in orders):
                raise AppError(422, 'E_VALIDATION', '停点或司机不属于此方案', item)
            source, previous_position = None, None
            for did, order in orders.items():
                if vid in order:
                    source, previous_position = did, order.index(vid)+1
                    order.remove(vid)
                    break
            if target is None:
                if source is not None:
                    remaining[vid] = dict(visit_id=vid, reason='manual', detail=dict(from_driver_id=source, previous_position=previous_position))
            else:
                position = item.get('position')
                order = orders[target]
                index = position-1 if position is not None and 1 <= position <= len(order)+1 else len(order)
                order.insert(index, vid)
                remaining.pop(vid, None)
        if any(orders[d['id']] for d in current['drivers'] if d.get('is_placeholder')):
            raise AppError(422, 'E_VALIDATION', '占位司机不能分配停点')
        assigned = [vid for order in orders.values() for vid in order]
        if len(assigned) != len(set(assigned)) or set(assigned) & set(remaining) or set(assigned) | set(remaining) != ids:
            raise AppError(422, 'E_VALIDATION', '停点去向校验失败')
        plan = recompute(snapshot, orders, departures, list(remaining.values()), current['metrics']['solver_version'])
        identity = (db.scalar(select(func.max(Solution.id))) or 0)+1
        truncate(db, row.project_id, row.version_no)
        new = persist(db, snapshot, {k:v for k,v in stored.items() if not k.startswith('_')}, plan, row.version_no+1, 'edited', identity)
        return complete(db, new)


def navigate(db, sid, action, header):
    with transaction(db):
        row = require_solution(db, sid)
        project = claim_active(db, row, header)
        query = select(Solution).where(Solution.project_id == row.project_id)
        if action == 'revert-to-solved':
            query = query.where(Solution.status == 'solved').order_by(Solution.version_no)
            code = 'E_NO_REVERT'
        else:
            query = query.where(Solution.version_no == row.version_no+(-1 if action == 'undo' else 1))
            code = 'E_NO_UNDO' if action == 'undo' else 'E_NO_REDO'
        target = db.scalar(query)
        if target is None:
            raise AppError(409, code, '没有可回退或恢复的方案')
        from app.models import Visit
        removed = set(db.scalars(select(Visit.id).where(Visit.project_id == row.project_id, Visit.archived == 1)))
        if removed.intersection(v['id'] for v in json.loads(target.options).get('_snapshot', {}).get('visits', [])):
            raise AppError(409, 'E_INPUT_CHANGED', '该历史版本含已删除停点，不能恢复，请重新优化')
        project.active_solution_id = target.id
        db.flush()
        return complete(db, target)


def activate(db, sid, header):
    with transaction(db):
        row = require_solution(db, sid)
        claim_version(db, row.project_id, header)
        project = get_project(db, row.project_id)
        project.active_solution_id = row.id
        db.flush()
        return dict(solution_id=sid, version=project.version)


def swap(db, sid, driver_a, driver_b, header):
    current = complete(db, require_solution(db, sid))
    orders = {d['id']:[s['visit_id'] for s in d['steps'] if s['visit_id'] is not None] for d in current['drivers']}
    if driver_a == driver_b or driver_a not in orders or driver_b not in orders:
        raise AppError(422, 'E_DRIVER_NOT_FOUND', '请选择本方案中两个不同司机')
    moves = [{'visit_id':vid, 'driver_id':target, 'position':i+1}
             for source,target in ((driver_a,driver_b),(driver_b,driver_a))
             for i,vid in enumerate(orders[source])]
    db.rollback()
    if not moves:
        raise AppError(422, 'E_VALIDATION', '两条路线均为空，无需交换')
    return move(db, sid, moves, header)


def force_schedule(db, sid, header):
    with transaction(db):
        row = require_solution(db, sid)
        claim_active(db, row, header)
        current = complete(db, row)
        stored = json.loads(row.options)
        snapshot = stored['_snapshot']
        orders = {d['id']:[s['visit_id'] for s in d['steps'] if s['visit_id'] is not None] for d in current['drivers']}
        departures = {d['id']:d['steps'][0]['arrival_min'] for d in current['drivers']}
        pending = []
        hard = stored.get('tw_mode') == 'hard'
        for item in current['unserved']:
            vid = item['visit_id']
            best = None
            reasons = []
            for driver in current['drivers']:
                if driver.get('locked') or driver.get('is_placeholder'):
                    continue
                for position in range(len(orders[driver['id']])+1):
                    candidate = {did:list(ids) for did,ids in orders.items()}
                    candidate[driver['id']].insert(position,vid)
                    trial = recompute(snapshot,candidate,departures,[],current['metrics']['solver_version'])
                    warnings = [w for w in trial['warnings'] if w.get('driver_id') == driver['id'] or w.get('visit_id') in candidate[driver['id']]]
                    blocked = next((code for code in ('OVER_CAPACITY','OVERTIME','LATE') if (code != 'LATE' or hard) and any(w['code'] == code for w in warnings)),None)
                    if blocked:
                        reasons.append(blocked)
                        continue
                    cost = trial['metrics']['total_distance_km']
                    if best is None or cost < best[0]:
                        best = (cost,candidate)
            if best:
                orders = best[1]
            else:
                reason = 'capacity' if reasons and all(r == 'OVER_CAPACITY' for r in reasons) else 'shift' if 'OVERTIME' in reasons else 'time_window' if 'LATE' in reasons else 'no_route'
                pending.append({'visit_id':vid, 'reason':reason, 'detail':{'message':'所有未锁定车辆的插入位置均违反此约束' if reasons else '没有可用的未锁定车辆', 'checked_constraints':sorted(set(reasons))}})
        plan = recompute(snapshot,orders,departures,pending,current['metrics']['solver_version'])
        identity = (db.scalar(select(func.max(Solution.id))) or 0)+1
        truncate(db,row.project_id,row.version_no)
        new = persist(db,snapshot,{k:v for k,v in stored.items() if not k.startswith('_')},plan,row.version_no+1,'edited',identity)
        return complete(db,new)
