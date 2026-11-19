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
    start = (driver.get('start_lat') if driver.get('start_lat') is not None else project.depot_lat,
             driver.get('start_lng') if driver.get('start_lng') is not None else project.depot_lng)
    end = (driver.get('end_lat') if driver.get('end_lat') is not None else start[0],
           driver.get('end_lng') if driver.get('end_lng') is not None else start[1])
    order, coordinates = [], [start]
    for step in driver['steps']:
        visit = step.get('visit')
        if step['visit_id'] is None or not visit:
            continue
        order.append(step['visit_id'])
        if visit.get('lat') is not None and visit.get('lng') is not None:
            coordinates.append((visit['lat'], visit['lng']))
    coordinates.append(end)
    plan_distance_km = sum((step.get('distance_m') or 0) for step in driver['steps']) / 1000
    result = road_route(coordinates)
    return {'solution_id': solution['id'], 'driver_id': did, 'version_no': solution['version_no'],
            'project_version': solution['project_version'], 'order': order,
            'plan_distance_km': plan_distance_km, 'depot': start, 'endpoint': end, **result}