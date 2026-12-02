from fastapi import APIRouter, Depends

from app.db import get_db
from app.errors import AppError
from app.services.solutions import read_solution
from app.services.projects import get_project
from app.services.osrm_endpoint import endpoint_for_city
from app.services.road_route import road_route
from app.services.driver_locations import coordinate_ok

router = APIRouter(prefix='/api')


def _endpoint(solution, db):
    return endpoint_for_city(get_project(db, solution['project_id']).city_code)


@router.get('/solutions/{sid}/drivers/{did}/road-route')
def driver_road_route(sid: int, did: int, db=Depends(get_db)):
    """Read-only road geometry for one driver's saved stop order (A-stage display only)."""
    solution = read_solution(db, sid)
    driver = next((d for d in solution['drivers'] if d['id'] == did), None)
    if driver is None:
        raise AppError(404, 'E_DRIVER_NOT_FOUND', '司机不属于此方案', {'driver_id': did})
    return _driver_payload(solution, driver, _endpoint(solution, db))


@router.get('/solutions/{sid}/road-routes')
def solution_road_routes(sid: int, db=Depends(get_db)):
    """Read-only road geometry for every driver's saved stop order, for the default map overlay."""
    solution = read_solution(db, sid)
    url = _endpoint(solution, db)
    return {'solution_id': solution['id'], 'version_no': solution['version_no'],
            'project_version': solution['project_version'],
            'drivers': [_driver_payload(solution, d, url) for d in solution['drivers']]}


def _driver_payload(solution, driver, url):
    start = tuple(driver['route_start']) if driver['route_start'] else (None, None)
    end = tuple(driver['route_end']) if driver['route_end'] else (None, None)
    order, coordinates, missing = [], [start], []

    def check(lat, lng, kind, label, index=None, visit_id=None, name=None):
        if not coordinate_ok(lat, lng):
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
    elif driver['route_location_stale']:
        result = {'status': 'error', 'source': 'offline', 'reason': '方案起终点已过期，请在司机页核对坐标并重算',
                  'geometry': None, 'road_km': None, 'base_drive_min': None, 'legs': [], 'waypoints': []}
    else:
        result = road_route(coordinates, url=url)
    return {'solution_id': solution['id'], 'driver_id': driver['id'], 'version_no': solution['version_no'],
            'project_version': solution['project_version'], 'order': order,
            'plan_distance_km': plan_distance_km, 'depot': start, 'endpoint': end, **result}
