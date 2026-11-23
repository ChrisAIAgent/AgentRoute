from fastapi import APIRouter, Depends

from app.db import get_db
from app.errors import AppError
from app.services.projects import get_project
from app.services.solutions import read_solution
from app.services.road_route import road_route

router = APIRouter(prefix='/api')


@router.get('/solutions/{sid}/drivers/{did}/road-route')
def driver_road_route(sid: int, did: int, db=Depends(get_db)):
    """Read-only road geometry for one driver's saved stop order (A-stage display only)."""
    solution = read_solution(db, sid)
    driver = next((d for d in solution['drivers'] if d['id'] == did), None)
    if driver is None:
        raise AppError(404, 'E_DRIVER_NOT_FOUND', '司机不属于此方案', {'driver_id': did})
    project = get_project(db, solution['project_id'])
    return _driver_payload(solution, driver, project)


@router.get('/solutions/{sid}/road-routes')
def solution_road_routes(sid: int, db=Depends(get_db)):
    """Read-only road geometry for every driver's saved stop order, for the default map overlay."""
    solution = read_solution(db, sid)
    project = get_project(db, solution['project_id'])
    return {'solution_id': solution['id'], 'version_no': solution['version_no'],
            'project_version': solution['project_version'],
            'drivers': [_driver_payload(solution, d, project) for d in solution['drivers']]}


def _driver_payload(solution, driver, project):
    # A depot pair is atomic: fully unset falls back (driver -> project depot, end -> start), but a
    # half-geocoded depot must surface as a gap instead of borrowing the other component's value.
    start = (driver.get('start_lat'), driver.get('start_lng'))
    if start[0] is None and start[1] is None:
        start = (project.depot_lat, project.depot_lng)
    end = (driver.get('end_lat'), driver.get('end_lng'))
    if end[0] is None and end[1] is None:
        end = start
    order, coordinates, missing = [], [start], []

    def check(lat, lng, kind, label, index=None, visit_id=None, name=None):
        if lat is None or lng is None:
            missing.append({'kind': kind, 'label': label, 'index': index, 'visit_id': visit_id, 'name': name})

    check(start[0], start[1], 'depot', '出发仓')
    for step in driver['steps']:
        visit = step.get('visit')
        if step['visit_id'] is None or not visit:
            continue
        order.append(step['visit_id'])
        index = len(order)
        name = visit.get('name')
        check(visit.get('lat'), visit.get('lng'), 'stop', f'第 {index} 站 {name or step["visit_id"]}',
              index, step['visit_id'], name)
        coordinates.append((visit.get('lat'), visit.get('lng')))
    check(end[0], end[1], 'depot', '返回仓')
    coordinates.append(end)
    plan_distance_km = sum((step.get('distance_m') or 0) for step in driver['steps']) / 1000
    if missing:
        # A skipped stop would masquerade as a complete route; refuse the whole route instead.
        reason = (f'{missing[0]["label"]}缺少坐标，无法计算完整道路路线' if len(missing) == 1
                  else f'{len(missing)} 处停点/仓库缺少坐标，无法计算完整道路路线')
        result = {'status': 'missing_coords', 'source': 'offline', 'reason': reason, 'geometry': None,
                  'road_km': None, 'base_drive_min': None, 'legs': [], 'waypoints': [], 'missing': missing}
    else:
        result = road_route(coordinates)
    return {'solution_id': solution['id'], 'driver_id': driver['id'], 'version_no': solution['version_no'],
            'project_version': solution['project_version'], 'order': order,
            'plan_distance_km': plan_distance_km, 'depot': start, 'endpoint': end, **result}