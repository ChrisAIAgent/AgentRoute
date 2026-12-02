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
from app.services import osrm_endpoint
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
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})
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


def test_distant_osrm_snap_rejects_geometry_even_with_ok_status(monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})
    coordinates = [(43.64, -79.39), (43.69, -79.38), (43.70, -79.37)]
    result = _ok_body(distance=0, duration=0)
    result['waypoints'] = [
        {'location': [-79.39, 43.64], 'distance': 300_000, 'name': 'Far depot'},
        {'location': [-79.38, 43.69], 'distance': 20, 'name': 'Covered stop'},
        {'location': [-79.37, 43.70], 'distance': rr.OSRM_MAX_SNAP_M + 1, 'name': 'Far stop'},
    ]
    monkeypatch.setattr(rr, '_get', lambda url: result)
    route = rr.road_route(coordinates)
    assert route['status'] == 'unreachable' and route['source'] == 'osrm'
    assert route['geometry'] is None
    assert route['road_km'] is None
    assert route['base_drive_min'] is None
    assert route['legs'] == [] and route['waypoints'] == []
    assert route['out_of_coverage'] == [
        {'index': 0, 'lat': 43.64, 'lng': -79.39, 'snapped_m': 300_000, 'name': 'Far depot'},
        {'index': 2, 'lat': 43.70, 'lng': -79.37, 'snapped_m': rr.OSRM_MAX_SNAP_M + 1, 'name': 'Far stop'},
    ]


def test_unreachable_points_at_first_broken_leg(client, project, monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})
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
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})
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
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})
    one = rr.road_route([(45.4, -73.5)])
    assert one['status'] == 'ok' and one['reason'] == 'single-point' and one['road_km'] == 0.0
    assert rr.road_route([])['reason'] == 'single-point'


def test_service_same_address_stops_still_route(monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})
    monkeypatch.setattr(rr, '_get', lambda url: _ok_body(distance=0.0, duration=0.0))
    assert rr.road_route([(45.4, -73.5), (45.4, -73.5), (45.4, -73.5)])['status'] == 'ok'


def test_service_cache_reuses_coordinate_sequence(monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})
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
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})

    def boom(url):
        raise urllib.error.URLError('connection refused')

    monkeypatch.setattr(rr, '_get', boom)
    body = rr.road_route([(45.4, -73.5), (45.41, -73.52)])
    assert body['status'] == 'offline' and body['source'] == 'offline'


def test_service_transient_offline_is_not_cached(monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})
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


def _save_route(client, project, specs, driver_kwargs=None):
    """One driver, depot -> specs -> depot. Coordinates are frozen into the saved snapshot."""
    with client.app.state.sessions() as db:
        d = Driver(project_id=project['id'], seq=1, name='D1', person_key='P1', capacity=30,
                   shift_start=480, shift_end=1200, start_address='depot')
        db.add(d)
        vs = [Visit(project_id=project['id'], name=n, lat=lat, lng=lng, duration_min=10, load=3,
                    tw_start=540, tw_end=1100) for n, lat, lng in specs]
        db.add_all(vs)
        db.commit()
        did, ids = d.id, [v.id for v in vs]
        snapshot, options = capture_inputs(db, project['id'], {})
        plan = recompute(snapshot, {did: ids}, {did: 540}, [], 'test')
        # Seed pre-fix snapshots directly. New plans reject these inputs.
        if driver_kwargs:
            snapshot['drivers'][0].update(driver_kwargs)
        result = save_plan(db, snapshot, options, plan)
    return result['solution_id'], did, ids


def _no_osrm(monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})
    monkeypatch.setattr(rr, '_get', lambda url: pytest.fail('OSRM must not be called for an incomplete route'))


def test_missing_middle_stop_refuses_whole_route(client, project, monkeypatch):
    _no_osrm(monkeypatch)
    sid, did, ids = _save_route(client, project, [('A', 45.401, -73.518), ('B', None, -73.517), ('C', 45.403, -73.516)])
    before = client.get(f"/api/projects/{project['id']}/solutions").json()['total']
    body = client.get(f"/api/solutions/{sid}/drivers/{did}/road-route").json()
    assert body['status'] == 'missing_coords' and body['source'] == 'offline'
    assert body['geometry'] is None and body['road_km'] is None and body['base_drive_min'] is None
    assert body['order'] == ids, 'the planned order still includes the gap stop'
    assert body['missing'] == [{'kind': 'stop', 'label': '第 2 站 B', 'index': 2, 'visit_id': ids[1], 'name': 'B'}]
    assert body['reason'] == '第 2 站 B缺少坐标，无法计算完整道路路线'
    solution = client.get(f"/api/solutions/{sid}").json()
    driver = next(d for d in solution['drivers'] if d['id'] == did)
    assert body['plan_distance_km'] == pytest.approx(sum(st['distance_m'] or 0 for st in driver['steps']) / 1000)
    assert client.get(f"/api/projects/{project['id']}/solutions").json()['total'] == before


def test_partial_start_depot_uses_project_depot(client, project, monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})
    monkeypatch.setattr(rr, '_get', lambda url: _ok_body())
    sid, did, _ = _save_route(client, project, [('A', 45.401, -73.518)],
                              driver_kwargs={'start_lat': 45.5, 'start_lng': None})
    body = client.get(f"/api/solutions/{sid}/drivers/{did}/road-route").json()
    assert body['status'] == 'ok'
    assert body['depot'] == [project['depot_lat'], project['depot_lng']]
    assert body['endpoint'] == [project['depot_lat'], project['depot_lng']]


def test_partial_end_depot_uses_start(client, project, monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})
    monkeypatch.setattr(rr, '_get', lambda url: _ok_body())
    sid, did, _ = _save_route(client, project, [('A', 45.401, -73.518)],
                              driver_kwargs={'start_lat': 45.5, 'start_lng': -73.6,
                                             'end_lat': 45.6, 'end_lng': None, 'end_address': 'end'})
    with client.app.state.sessions() as db:
        driver = db.get(Driver, did)
        driver.start_lat, driver.start_lng = 45.5, -73.6
        driver.end_lat, driver.end_lng, driver.end_address = 45.6, None, 'end'
        db.commit()
    body = client.get(f"/api/solutions/{sid}/drivers/{did}/road-route").json()
    assert body['status'] == 'ok'
    assert body['depot'] == [45.5, -73.6]
    assert body['endpoint'] == [45.5, -73.6]


def test_multiple_missing_lists_stop_numbers_and_orders(client, project, monkeypatch):
    _no_osrm(monkeypatch)
    sid, did, ids = _save_route(client, project, [('A', 45.401, -73.518), ('B', None, -73.517),
                                                  ('C', 45.403, None), ('D', 45.404, -73.515)])
    body = client.get(f"/api/solutions/{sid}/drivers/{did}/road-route").json()
    assert body['status'] == 'missing_coords'
    assert [(m['index'], m['name'], m['visit_id']) for m in body['missing']] == [(2, 'B', ids[1]), (3, 'C', ids[2])]
    assert body['reason'] == '2 处停点/仓库缺少坐标，无法计算完整道路路线'


def test_same_address_distinct_orders_still_route(client, project, monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})
    monkeypatch.setattr(rr, '_get', lambda url: _ok_body(distance=0.0, duration=0.0))
    sid, did, ids = _save_route(client, project, [('A', 45.4, -73.5), ('B', 45.4, -73.5)])
    body = client.get(f"/api/solutions/{sid}/drivers/{did}/road-route").json()
    assert body['status'] == 'ok' and body['order'] == ids


def test_coordinates_restored_then_routes_ok(client, project, monkeypatch):
    _no_osrm(monkeypatch)
    sid, did, ids = _save_route(client, project, [('A', 45.401, -73.518), ('B', None, -73.517)])
    assert client.get(f"/api/solutions/{sid}/drivers/{did}/road-route").json()['status'] == 'missing_coords'
    with client.app.state.sessions() as db:
        visit = db.get(Visit, ids[1])
        visit.lat, visit.lng = 45.402, -73.517
        db.commit()
        snapshot, options = capture_inputs(db, project['id'], {})
        plan = recompute(snapshot, {did: ids}, {did: 540}, [], 'test')
        result = save_plan(db, snapshot, options, plan)
    monkeypatch.setattr(rr, '_get', lambda url: _ok_body())
    body = client.get(f"/api/solutions/{result['solution_id']}/drivers/{did}/road-route").json()
    assert body['status'] == 'ok' and body['source'] == 'osrm'


def test_route_url_pins_continue_straight_false():
    # The self-hosted OSRM build defaults continue_straight to true when omitted, forcing
    # via-point detours that diverge from the /table matrix; the parameter must stay explicit.
    url = rr._route_url([(45.40021, -73.51757), (45.421, -73.518)], 'http://osrm.test')
    assert 'continue_straight=false' in url


def test_batch_returns_every_driver_in_saved_order(client, project, monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', 'http://osrm.test')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})
    monkeypatch.setattr(rr, '_get', lambda url: _ok_body())
    s = seed(client, project)
    before = client.get(f"/api/projects/{project['id']}/solutions").json()['total']
    r = client.get(f"/api/solutions/{s['id']}/road-routes")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['solution_id'] == s['id'] and body['version_no'] == s['version_no']
    assert body['project_version'] == s['project_version']
    assert [d['driver_id'] for d in body['drivers']] == [d['id'] for d in s['drivers']]
    for payload, driver in zip(body['drivers'], s['drivers']):
        assert payload['status'] == 'ok' and payload['source'] == 'osrm' and payload['geometry']
        assert payload['order'] == [st['visit_id'] for st in driver['steps'] if st['visit_id'] is not None]
    assert client.get(f"/api/projects/{project['id']}/solutions").json()['total'] == before


def test_batch_offline_degrades_every_driver(client, project, monkeypatch):
    monkeypatch.setattr(rr, 'OSRM_URL', '')
    s = seed(client, project)
    body = client.get(f"/api/solutions/{s['id']}/road-routes").json()
    assert body['drivers'] and all(d['status'] == 'offline' and d['source'] == 'offline'
                                   and d['geometry'] is None for d in body['drivers'])


def test_batch_missing_coords_refuses_that_driver_without_osrm(client, project, monkeypatch):
    _no_osrm(monkeypatch)
    sid, did, ids = _save_route(client, project, [('A', 45.401, -73.518), ('B', None, -73.517)])
    body = client.get(f"/api/solutions/{sid}/road-routes").json()
    assert [d['driver_id'] for d in body['drivers']] == [did]
    assert body['drivers'][0]['status'] == 'missing_coords' and body['drivers'][0]['geometry'] is None
    assert body['drivers'][0]['order'] == ids


def test_batch_unknown_solution_404(client):
    r = client.get('/api/solutions/999999/road-routes')
    assert r.status_code == 404
