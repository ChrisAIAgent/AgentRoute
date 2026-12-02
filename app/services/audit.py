"""Transactional audit on the single plan_edit stream."""
import json

from sqlalchemy import or_, select, update

from app.models import Driver, PlanEdit, Solution, Visit, timestamp


def actor_name(request):
    return getattr(request.state, 'account', None) or 'local'


def solution_view(db, project):
    from app.services.solutions import read_solution
    return read_solution(db, project.active_solution_id) if project.active_solution_id else None


def capture(db, project):
    from app.services.projects import serialize
    return {
        'project': serialize(project),
        'solution': solution_view(db, project),
        'drivers': [serialize(row) for row in db.scalars(
            select(Driver).where(Driver.project_id == project.id).order_by(Driver.seq, Driver.id))],
        'visits': [serialize(row) for row in db.scalars(
            select(Visit).where(Visit.project_id == project.id).order_by(Visit.id))],
    }


def fields_changed(before, after):
    return {key: [before.get(key), after.get(key)] for key in before.keys() | after.keys()
            if before.get(key) != after.get(key)}


def snapshot_id(state):
    solution = state.get('solution') if state and 'solution' in state else state
    return solution['id'] if solution else None


def record_event(db, project, account, kind, *, before=None, after=None, delta=None,
                 resources=(), state='recorded', journal=False, transition_version=None):
    detail = {**(delta or {}), 'before': before, 'after': after}
    row = PlanEdit(project_id=project.id, version=project.version, account=account,
                   kind=kind, before_solution=snapshot_id(before), after_solution=snapshot_id(after),
                   resources=json.dumps(sorted(resources)), delta=json.dumps(detail, ensure_ascii=False),
                   state=state, journal=journal, transition_version=transition_version)
    db.add(row)
    return row


def record_input(db, project, actor, kind, before, **detail):
    db.flush()
    return record_event(db, project, actor, kind, before=before, after=capture(db, project), delta=detail)


def route_order(state):
    return {d['id']: [step['visit_id'] for step in d['steps'] if step['visit_id'] is not None]
            for d in state['drivers']}


def record_route(db, project, actor, kind, before, after, command=None, **detail):
    detail['sequence_changed'] = route_order(before) != route_order(after)
    if command:
        return command.record(db, project, before, after, kind=kind, detail=detail)
    return record_event(db, project, actor, kind, before=before, after=after, delta=detail,
                        state='recorded' if detail['sequence_changed'] else 'noop')


def orphan_solutions(db, pid, ids):
    if ids:
        db.execute(update(PlanEdit).where(
            PlanEdit.project_id == pid, PlanEdit.orphaned_at.is_(None),
            or_(PlanEdit.before_solution.in_(ids), PlanEdit.after_solution.in_(ids)),
        ).values(orphaned_at=timestamp()))
