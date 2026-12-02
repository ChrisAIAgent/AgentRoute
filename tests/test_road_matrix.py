import csv
import io
import json
import math
import threading
import time
import urllib.parse

import pytest

from app.services import matrix as matrix_service
from app.services import osrm_endpoint
from app.services import road_matrix
from app.services.manual_plan import recompute
from app.services.matrix import build_matrix, haversine_m
from app.services.scheduler import lay_out_route
from conftest import preview, commit, xlsx


@pytest.fixture(autouse=True)
def _clear_caches():
    matrix_service._cache.clear()
    road_matrix._cache.clear()
    yield
    matrix_service._cache.clear()
    road_matrix._cache.clear()


def _fake_osrm(monkeypatch, points, null_pairs=(), fail=None, record=None):
    monkeypatch.setattr(matrix_service, 'OSRM_URL', 'http://fake-osrm')
    monkeypatch.setattr(road_matrix, 'OSRM_URL', 'http://fake-osrm')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', 'http://fake-osrm')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})

    def road_m(i, j):
        if i == j:
            return 0.0
        return haversine_m(points[i], points[j], 1) * 1.4 + (100.0 if i > j else 0.0)

    def road_s(i, j):
        return road_m(i, j) / 1000 / 45 * 3600

    def fake_get(url):
        if record is not None:
            record.append(url)
        if fail:
            raise fail
        parsed = urllib.parse.urlsplit(url)
        query = urllib.parse.parse_qs(parsed.query)
        requested = parsed.path.rsplit('/', 1)[-1].split(';')
        expected = [f'{lng:.6f},{lat:.6f}' for lat, lng in points]
        global_indices = list(range(len(points))) if requested == expected else [expected.index(p) for p in requested]
        n = len(requested)
        assert n <= road_matrix.OSRM_TABLE_CHUNK
        sources = list(range(n)) if query['sources'][0] == 'all' else [int(x) for x in query['sources'][0].split(';')]
        dests = list(range(n)) if query['destinations'][0] == 'all' else [int(x) for x in query['destinations'][0].split(';')]
        distances, durations = [], []
        for i in (global_indices[x] for x in sources):
            drow, srow = [], []
            for j in (global_indices[x] for x in dests):
                if (i, j) in null_pairs:
                    drow.append(None)
                    srow.append(None)
                else:
                    drow.append(road_m(i, j))
                    srow.append(road_s(i, j))
            distances.append(drow)
            durations.append(srow)
        return {'code': 'Ok', 'distances': distances, 'durations': durations}

    monkeypatch.setattr(road_matrix, '_get', fake_get)
    return road_m, road_s


def _snapshot(visits=None, drivers=None, mode='road'):
    visits = visits if visits is not None else [
        dict(id=1, lat=45.411, lng=-73.518, tw_start=None, tw_end=None, duration_min=10, load=1),
        dict(id=2, lat=45.421, lng=-73.518, tw_start=None, tw_end=None, duration_min=10, load=1),
        dict(id=3, lat=45.431, lng=-73.518, tw_start=None, tw_end=None, duration_min=10, load=1)]
    drivers = drivers if drivers is not None else [
        dict(id=1, shift_start=480, shift_end=1200, capacity=0, speed_kmh=None, speed_factor=None, start_lat=None, start_lng=None)]
    return dict(project=dict(id=1, version=1, depot_lat=45.40021, depot_lng=-73.51757,
                             settings=json.dumps({'matrix_mode': mode})),
                visits=visits, drivers=drivers)


def test_chunk_ranges_pure():
    assert road_matrix.chunk_ranges(0, 100) == []
    assert road_matrix.chunk_ranges(100, 100) == [list(range(100))]
    assert road_matrix.chunk_ranges(150, 100) == [list(range(100)), list(range(100, 150))]


def test_road_matrix_directed_and_minute_ceil(monkeypatch):
    snapshot = _snapshot()
    points = [(v['lat'], v['lng']) for v in snapshot['visits']] + [(45.40021, -73.51757)]
    road_m, road_s = _fake_osrm(monkeypatch, points)
    result = build_matrix(snapshot)
    assert result['mode'] == 'road' and result['source'] == 'osrm'
    assert result['degraded'] is None and result['fallback_cells'] == 0
    n = len(points)
    for i in range(n):
        for j in range(n):
            assert result['metres'][i][j] == pytest.approx(road_m(i, j))
            assert result['travel'][i][j] == math.ceil(road_s(i, j) / 60)
    assert result['metres'][0][3] != result['metres'][3][0]  # directed, not symmetric


def test_distant_osrm_snaps_fall_back_only_on_affected_pairs(monkeypatch):
    snapshot = _snapshot()
    snapshot['visits'][0].update(lat=43.65, lng=-79.39)
    points = [(v['lat'], v['lng']) for v in snapshot['visits']] + [(45.40021, -73.51757)]
    road_m, _ = _fake_osrm(monkeypatch, points)
    response = road_matrix._get

    def table(url):
        body = response(url)
        waypoints = [{'distance': 300_000}, {'distance': 10}, {'distance': 10}, {'distance': 10}]
        return {**body, 'sources': waypoints, 'destinations': waypoints}

    monkeypatch.setattr(road_matrix, '_get', table)
    matrix = build_matrix(snapshot)
    assert matrix['fallback_cells'] == 6
    assert matrix['metres'][0][1] == pytest.approx(haversine_m(points[0], points[1]))
    assert matrix['metres'][2][1] == pytest.approx(road_m(2, 1))


def test_factor_divides_road_seconds_and_kmh_precedence(monkeypatch):
    points = [(45.411, -73.518), (45.421, -73.518), (45.431, -73.518), (45.40021, -73.51757)]
    road_m, road_s = _fake_osrm(monkeypatch, points)
    base = build_matrix(_snapshot(drivers=[dict(id=1, shift_start=480, shift_end=1200, capacity=0, speed_kmh=None, speed_factor=None, start_lat=None, start_lng=None)]))
    fast = build_matrix(_snapshot(drivers=[dict(id=1, shift_start=480, shift_end=1200, capacity=0, speed_kmh=None, speed_factor=1.3, start_lat=None, start_lng=None)]))
    assert fast['metres'] == base['metres']
    for i in range(4):
        for j in range(4):
            assert fast['vehicle_travel'][1][i][j] == math.ceil(road_s(i, j) / 1.3 / 60)
    both = build_matrix(_snapshot(drivers=[dict(id=1, shift_start=480, shift_end=1200, capacity=0, speed_kmh=52, speed_factor=1.3, start_lat=None, start_lng=None)]))
    for i in range(4):
        for j in range(4):
            assert both['vehicle_travel'][1][i][j] == math.ceil(road_m(i, j) / 1000 / 52 * 60)


def test_null_pair_falls_back_per_cell_with_warning(monkeypatch):
    snapshot = _snapshot()
    points = [(v['lat'], v['lng']) for v in snapshot['visits']] + [(45.40021, -73.51757)]
    _fake_osrm(monkeypatch, points, null_pairs=((1, 2),))
    result = build_matrix(snapshot)
    assert result['source'] == 'osrm' and result['fallback_cells'] == 1
    monkeypatch.setattr(matrix_service, 'OSRM_URL', '')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', '')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})
    geo = build_matrix(_snapshot(mode='geometric'))
    assert result['metres'][1][2] == geo['metres'][1][2]
    assert result['travel'][1][2] == geo['travel'][1][2]
    assert result['metres'][0][1] != geo['metres'][0][1]


def test_road_mode_without_osrm_degrades_visibly(monkeypatch):
    monkeypatch.setattr(matrix_service, 'OSRM_URL', '')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', '')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})
    road = build_matrix(_snapshot(mode='road'))
    geo = build_matrix(_snapshot(mode='geometric'))
    assert road['mode'] == 'road' and road['source'] == 'geometric'
    assert road['degraded'] == 'OSRM_URL 未配置'
    assert road['metres'] == geo['metres'] and road['travel'] == geo['travel']


def test_timeout_degrades_and_does_not_stick(monkeypatch):
    snapshot = _snapshot()
    points = [(v['lat'], v['lng']) for v in snapshot['visits']] + [(45.40021, -73.51757)]
    _fake_osrm(monkeypatch, points, fail=TimeoutError('slow'))
    down = build_matrix(snapshot)
    assert down['source'] == 'geometric' and 'OSRM 不可达' in down['degraded']
    _fake_osrm(monkeypatch, points)
    up = build_matrix(snapshot)
    assert up['source'] == 'osrm' and up['degraded'] is None


def test_legacy_geometric_setting_uses_cached_road_matrix(monkeypatch):
    snapshot = _snapshot()
    points = [(v['lat'], v['lng']) for v in snapshot['visits']] + [(45.40021, -73.51757)]
    record = []
    _fake_osrm(monkeypatch, points, record=record)
    road = build_matrix(snapshot)
    calls = len(record)
    again = build_matrix(snapshot)
    assert again is road and len(record) == calls
    geo = build_matrix(_snapshot(mode='geometric'))
    assert geo is road and len(record) == calls


def test_chunked_table_assembles_full_matrix(monkeypatch):
    visits = [dict(id=i + 1, lat=45.40 + i * 0.001, lng=-73.52 + (i % 7) * 0.001,
                   tw_start=None, tw_end=None, duration_min=5, load=1) for i in range(149)]
    snapshot = _snapshot(visits=visits)
    points = [(v['lat'], v['lng']) for v in visits] + [(45.40021, -73.51757)]
    record = []
    road_m, road_s = _fake_osrm(monkeypatch, points, record=record)
    result = build_matrix(snapshot)
    assert len(record) == 9  # Three 50-point blocks keep every request at <=100 coordinates.
    for url in record:
        parsed = urllib.parse.urlsplit(url)
        query = urllib.parse.parse_qs(parsed.query)
        assert len(parsed.path.rsplit('/', 1)[-1].split(';')) <= 100
        for side in ('sources', 'destinations'):
            assert len(query[side][0].split(';')) <= 100
    for i in (0, 99, 100, 149):
        for j in (0, 50, 100, 149):
            assert result['metres'][i][j] == pytest.approx(road_m(i, j))
            assert result['travel'][i][j] == math.ceil(road_s(i, j) / 60)


def test_invalid_coordinate_row_falls_back(monkeypatch):
    visits = [dict(id=1, lat=45.411, lng=-73.518, tw_start=None, tw_end=None, duration_min=10, load=1),
              dict(id=2, lat=None, lng=None, tw_start=None, tw_end=None, duration_min=10, load=1)]
    snapshot = _snapshot(visits=visits)
    points = [(45.411, -73.518), (45.40021, -73.51757)]
    _fake_osrm(monkeypatch, points)
    result = build_matrix(snapshot)
    monkeypatch.setattr(matrix_service, 'OSRM_URL', '')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', '')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})
    geo = build_matrix(_snapshot(visits=visits, mode='geometric'))
    assert result['fallback_cells'] == 4  # row+col of the invalid point, off-diagonal
    assert result['metres'][1] == geo['metres'][1]
    assert result['metres'][0][1] == geo['metres'][0][1]
    assert result['metres'][0][2] != geo['metres'][0][2]


def test_speed_ratio_and_wait_increase_on_road_base(monkeypatch):
    points = [(45.411, -73.518), (45.40021, -73.51757)]
    road_m, road_s = _fake_osrm(monkeypatch, points)
    visits = [dict(id=1, lat=45.411, lng=-73.518, tw_start=900, tw_end=None, duration_min=10, load=1)]
    slow = build_matrix(_snapshot(visits=visits, drivers=[dict(id=1, shift_start=480, shift_end=1200, capacity=0, speed_kmh=None, speed_factor=None, start_lat=None, start_lng=None)]))
    fast = build_matrix(_snapshot(visits=visits, drivers=[dict(id=1, shift_start=480, shift_end=1200, capacity=0, speed_kmh=None, speed_factor=1.3, start_lat=None, start_lng=None)]))
    indices = {1: 0, ('depot', 1): 1}
    visits_by_id = {v['id']: v for v in visits}
    slow_driver = dict(id=1, shift_start=480, shift_end=1200, capacity=0, speed_kmh=None, speed_factor=None, start_lat=None, start_lng=None)
    fast_driver = dict(id=1, shift_start=480, shift_end=1200, capacity=0, speed_kmh=None, speed_factor=1.3, start_lat=None, start_lng=None)
    layout_slow = lay_out_route(slow_driver, [1], visits_by_id, indices, slow, 480)
    layout_fast = lay_out_route(fast_driver, [1], visits_by_id, indices, fast, 480)
    assert layout_slow['steps'][1]['distance_m'] == layout_fast['steps'][1]['distance_m']
    assert layout_slow['steps'][1]['finish_min'] - layout_slow['steps'][1]['start_min'] == 10
    assert layout_fast['steps'][1]['start_min'] == layout_slow['steps'][1]['start_min'] == 900
    assert layout_fast['steps'][1]['idle_min'] > layout_slow['steps'][1]['idle_min']
    assert layout_fast['returned_min'] < layout_slow['returned_min']
    base_min = math.ceil(road_s(1, 0) / 60)
    assert layout_slow['steps'][1]['arrival_min'] == 480 + base_min
    assert layout_fast['steps'][1]['arrival_min'] == 480 + math.ceil(road_s(1, 0) / 1.3 / 60)


def _load(client, project, snapshot, offset=0):
    drivers = xlsx([['Driver Name', 'Start Address', 'Shift Start', 'Shift End', 'Capacity']] + [
        [d['name'], 'depot', '08:00', '20:00', d['capacity']] for d in snapshot['drivers']])
    visits = xlsx([['Name', 'Address', 'lat', 'lng', 'Duration', 'Load']] + [
        [v['name'], 'address', v['lat'], v['lng'], v['duration_min'], v['load']] for v in snapshot['visits']])
    for version, kind, content in [(offset, 'drivers', drivers), (offset + 1, 'visits', visits)]:
        report = preview(client, project, 'road.xlsx', content, kind)
        assert commit(client, project, report, version).status_code == 200


def _wait_job(client, key):
    for _ in range(500):
        response = client.get(f'/api/jobs/{key}')
        if response.json()['state'] != 'running':
            return response
        time.sleep(.01)
    raise AssertionError('solve timed out')


def test_settings_roundtrip_and_solve_export_consistency(client, project, small_snapshot, monkeypatch):
    _load(client, project, small_snapshot)
    pid = project['id']
    # The production solver runs in a subprocess: fake OSRM must be a real local HTTP endpoint.
    import http.server

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            # urlparse would split the ';'-joined coordinates into .params; use the raw path.
            raw_path = self.path.split('?', 1)[0]
            parsed = urllib.parse.urlparse(self.path)
            points = [(float(lat), float(lng)) for lng, lat in
                      (pair.split(',') for pair in raw_path.split('/')[-1].split(';'))]
            query = urllib.parse.parse_qs(parsed.query)
            n = len(points)
            sources = list(range(n)) if query['sources'][0] == 'all' else [int(x) for x in query['sources'][0].split(';')]
            dests = list(range(n)) if query['destinations'][0] == 'all' else [int(x) for x in query['destinations'][0].split(';')]

            def road_m(i, j):
                return 0.0 if i == j else haversine_m(points[i], points[j], 1) * 1.4 + (100.0 if i > j else 0.0)

            distances = [[road_m(i, j) for j in dests] for i in sources]
            durations = [[road_m(i, j) / 1000 / 45 * 3600 for j in dests] for i in sources]
            body = json.dumps({'code': 'Ok', 'distances': distances, 'durations': durations}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f'http://127.0.0.1:{server.server_address[1]}'
    monkeypatch.setenv('CHRISDISPATCH_OSRM_URL', url)
    monkeypatch.setattr(matrix_service, 'OSRM_URL', url)
    monkeypatch.setattr(road_matrix, 'OSRM_URL', url)
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', url)
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})
    try:
        assert client.patch(f'/api/projects/{pid}/settings', json={'matrix_mode': 'air'}, headers={'If-Match': '2'}).status_code == 422
        assert client.patch(f'/api/projects/{pid}/settings', json={'matrix_mode': 'road'}, headers={'If-Match': '2'}).status_code == 200
        started = client.post(f'/api/projects/{pid}/solve', json={'options': {'time_limit_s': 1}})
        job = _wait_job(client, started.json()['job_id'])
        assert job.status_code == 200, job.text
        sid = job.json()['result']['solution_id']
        plan = client.get(f'/api/solutions/{sid}').json()
        assert plan['metrics']['matrix_mode'] == 'road' and plan['metrics']['distance_source'] == 'osrm', plan['metrics']
        assert plan['matrix_provenance']['distance_source'] == 'osrm'
        summary = client.get(f'/api/projects/{pid}/export/summary').content.decode('utf-8-sig')
        rows = list(csv.DictReader(io.StringIO(summary)))
        for driver in plan['drivers']:
            row = next(r for r in rows if r['Driver Name'] == driver['name'])
            assert float(row['Distance(km)']) == pytest.approx(sum(s['distance_m'] for s in driver['steps']) / 1000, abs=1e-6)
        assert float(sum(float(r['Distance(km)']) for r in rows)) == pytest.approx(plan['metrics']['total_distance_km'], abs=1e-6)
        geo_before = client.get(f'/api/projects/{pid}/export/solution').content
        assert client.patch(f'/api/projects/{pid}/settings', json={'matrix_mode': 'geometric'}, headers={'If-Match': str(client.get(f'/api/projects/{pid}').json()['version'])}).status_code == 200
        assert client.get(f'/api/projects/{pid}/export/solution').content == geo_before  # saved road version stays frozen
        started = client.post(f'/api/projects/{pid}/solve', json={'options': {'time_limit_s': 1}})
        geo_job = _wait_job(client, started.json()['job_id'])
        geo_plan = client.get(f"/api/solutions/{geo_job.json()['result']['solution_id']}").json()
        assert geo_plan['metrics']['distance_source'] == 'osrm'
    finally:
        server.shutdown()
        server.server_close()


def test_draft_and_retained_recompute_modes(client, project, small_snapshot, monkeypatch):
    pid = project['id']
    assert client.patch(f'/api/projects/{pid}/settings', json={'matrix_mode': 'road'}, headers={'If-Match': '0'}).status_code == 200
    points = [(v['lat'], v['lng']) for v in small_snapshot['visits']] + \
             [(small_snapshot['project']['depot_lat'], small_snapshot['project']['depot_lng'])] * len(small_snapshot['drivers'])
    _fake_osrm(monkeypatch, points)
    _load(client, project, small_snapshot, offset=1)
    draft = client.get(f'/api/projects/{pid}').json()
    plan = client.get(f"/api/solutions/{draft['current_solution']}").json()
    assert plan['metrics']['matrix_mode'] == 'road' and plan['metrics']['distance_source'] == 'osrm'
    snapshot = dict(project=dict(id=pid, version=99, depot_lat=small_snapshot['project']['depot_lat'],
                                 depot_lng=small_snapshot['project']['depot_lng'], settings=json.dumps({'matrix_mode': 'road'})),
                    visits=small_snapshot['visits'], drivers=small_snapshot['drivers'])
    orders = {d['id']: [s['visit_id'] for s in d['steps'] if s['visit_id'] is not None] for d in plan['drivers']}
    retained = {d['id']: d for d in plan['drivers']}
    kept = recompute(snapshot, orders, {}, [], 'test', retained=retained)
    assert kept['metrics']['matrix_mode'] == 'retained' and kept['metrics']['distance_source'] == 'retained'
    fresh = recompute(snapshot, orders, {}, [], 'test')
    assert fresh['metrics']['matrix_mode'] == 'road' and fresh['metrics']['distance_source'] == 'osrm'
