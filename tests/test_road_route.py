"""A-stage road-route display: offline-safe envelope, OSRM parsing, segment localization, cache.

These guard the regression-prone behaviours of the read-only road layer: it must never change the
saved order, the geometric plan distance, the version chain or the CSV contract, and every OSRM
failure mode must degrade to a locatable status instead of raising.
"""
import urllib.error
from collections import OrderedDict

import pytest

from app.models import Driver, Visit
from app.services import road_route as rr
from app.services.solutions import capture_inputs
from app.services.solution_edits import save_plan
from app.services.manual_plan import recompute
from test_solution_moves import seed


@pytest.fixture(autouse=True)
def isolated_cache(monkeypatch):
    monkeypatch.setattr(rr, '_cache', OrderedDict())


def _ok_body(distance=12345.0, duration=600.0, geometry=None):
    return {'code': 'Ok', 'routes': [{'distance': distance, 'duration': duration,
            'geometry': geometry or {'type': 'LineString', 'coordinates': [[-73.518, 45.401], [-73.517, 45.402]]},
            'legs': [{'distance': distance, 'duration': duration}]}],
            'waypoints': [{'location': [-73.518, 45.401], 'distance': 3.2, 'name': 'A'}]}


def test_offline_keeps_order_plan_distance_and_version(client, project, monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', '')
    s = seed(client, project)
    d = s['drivers'][0]
    before = client.get(f"/api/projects/{project['id']}/solutions").json()['total']
    r = client.get(f"/api/solutions/{s['id']}/drivers/{d['id']}/road-route")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['status'] == 'offline' and body['source'] == 'offline' and body['geometry'] is None
    assert body['solution_id'] == s['id'] and body['version_no'] == s['version_no']
    assert body['project_version'] == s['project_version']
    assert body['order'] == [st['visit_id'] for st in d['steps'] if st['visit_id'] is not None]
    assert body['plan_distance_km'] == pytest.approx(sum(st['distance_m'] or 0 for st in d['steps']) / 1000)
    assert client.get(f"/api/projects/{project['id']}/solutions").json()['total'] == before
    assert client.get(f"/api/solutions/{s['id']}").json() == s


def test_unknown_driver_404(client, project):
    s = seed(client, project)
    r = client.get(f"/api/solutions/{s['id']}/drivers/999999/road-route")
    assert r.status_code == 404 and r.json()['code'] == 'E_DRIVER_NOT_FOUND'


def test_ok_parses_km_minutes_geometry_legs_waypoints(client, project, monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', 'http://osrm.test')
    geometry = {'type': 'LineString', 'coordinates': [[-73.518, 45.401], [-73.517, 45.402]]}
    monkeypatch.setattr(rr, '_get', lambda url: _ok_body(geometry=geometry))
    s = seed(client, project)
    d = s['drivers'][0]
    body = client.get(f"/api/solutions/{s['id']}/drivers/{d['id']}/road-route").json()
    assert body['status'] == 'ok' and body['source'] == 'osrm'
    assert body['geometry'] == geometry
    assert body['road_km'] == pytest.approx(12.345)
    assert body['base_drive_min'] == pytest.approx(10.0)
    assert body['legs'] == [{'distance_m': 12345.0, 'duration_s': 600.0}]
    assert body['waypoints'][0]['snapped_m'] == 3.2


def test_unreachable_points_at_first_broken_leg(client, project, monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', 'http://osrm.test')
    pair = {'n': 0}

    def fake_get(url):
        if url.count(';') >= 2:
            return {'code': 'NoRoute'}
        pair['n'] += 1
        return {'code': 'Ok'} if pair['n'] == 1 else {'code': 'NoRoute'}

    monkeypatch.setattr(rr, '_get', fake_get)
    s = seed(client, project)
    d = s['drivers'][0]
    body = client.get(f"/api/solutions/{s['id']}/drivers/{d['id']}/road-route").json()
    assert body['status'] == 'unreachable'
    assert body['failed_leg']['from_index'] == 1 and body['failed_leg']['to_index'] == 2
    assert body['failed_leg']['cause'] == 'NoRoute'


def test_distinct_start_and_end_depot(client, project, monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', 'http://osrm.test')
    seen = {}

    def fake_get(url):
        seen['url'] = url
        return _ok_body(distance=0.0, duration=0.0)

    monkeypatch.setattr(rr, '_get', fake_get)
    with client.app.state.sessions() as db:
        ds = [Driver(project_id=project['id'], seq=i + 1, name=f'D{i}', person_key=f'P{i}',
                     capacity=10, shift_start=660, shift_end=1000, start_address='depot') for i in range(2)]
        ds[0].start_lat, ds[0].start_lng = 45.5, -73.6
        ds[0].end_address, ds[0].end_lat, ds[0].end_lng = 'end', 45.6, -73.7
        db.add_all(ds)
        vs = [Visit(project_id=project['id'], name=f'V{i}', lat=45.401 + i * .001, lng=-73.518,
                    duration_min=10, load=3, tw_start=690, tw_end=950) for i in range(3)]
        db.add_all(vs)
        db.commit()
        did = ds[0].id
        snapshot, options = capture_inputs(db, project['id'], {})
        orders = {ds[0].id: [vs[0].id, vs[1].id], ds[1].id: [vs[2].id]}
        plan = recompute(snapshot, orders, {ds[0].id: 720, ds[1].id: 730}, [], 'test')
        result = save_plan(db, snapshot, options, plan)
    s = client.get(f"/api/solutions/{result['solution_id']}").json()
    body = client.get(f"/api/solutions/{s['id']}/drivers/{did}/road-route").json()
    assert body['depot'] == [45.5, -73.6]
    assert body['endpoint'] == [45.6, -73.7]
    assert '-73.600000,45.500000' in seen['url']
    assert '-73.700000,45.600000' in seen['url']


def test_service_single_point_empty_and_offline(monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', '')
    assert rr.road_route([(45.4, -73.5)])['status'] == 'offline'
    monkeypatch.setattr(rr, 'OSRM_URL', 'http://osrm.test')
    one = rr.road_route([(45.4, -73.5)])
    assert one['status'] == 'ok' and one['reason'] == 'single-point' and one['road_km'] == 0.0
    assert rr.road_route([])['reason'] == 'single-point'


def test_service_same_address_stops_still_route(monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(rr, '_get', lambda url: _ok_body(distance=0.0, duration=0.0))
    assert rr.road_route([(45.4, -73.5), (45.4, -73.5), (45.4, -73.5)])['status'] == 'ok'


def test_service_cache_reuses_coordinate_sequence(monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', 'http://osrm.test')
    calls = {'n': 0}

    def fake_get(url):
        calls['n'] += 1
        return _ok_body()

    monkeypatch.setattr(rr, '_get', fake_get)
    coords = [(45.40, -73.51), (45.41, -73.52)]
    assert rr.road_route(coords) == rr.road_route(coords)
    assert calls['n'] == 1
    rr.road_route([(45.40, -73.51), (45.42, -73.53)])
    assert calls['n'] == 2


def test_service_network_error_degrades_offline(monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', 'http://osrm.test')

    def boom(url):
        raise urllib.error.URLError('connection refused')

    monkeypatch.setattr(rr, '_get', boom)
    body = rr.road_route([(45.4, -73.5), (45.41, -73.52)])
    assert body['status'] == 'offline' and body['source'] == 'offline'


def test_service_transient_offline_is_not_cached(monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', 'http://osrm.test')
    state = {'down': True}

    def flaky(url):
        if state['down']:
            raise urllib.error.URLError('connection refused')
        return _ok_body()

    monkeypatch.setattr(rr, '_get', flaky)
    coords = [(45.4, -73.5), (45.41, -73.52)]
    assert rr.road_route(coords)['status'] == 'offline'
    state['down'] = False
    # OSRM recovered: the same coordinate sequence must re-fetch, not replay the cached outage.
    assert rr.road_route(coords)['status'] == 'ok'