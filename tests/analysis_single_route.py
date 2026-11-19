"""Replay single-route optimization with the production scheduler and a frozen baseline.

Run from the repository root with PYTHONPATH=. and an output directory. Set
CHRISDISPATCH_OSRM_URL to include the road replays.
"""
import csv
import hashlib
import json
import math
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from time import perf_counter

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.config import OSRM_URL
from app.main import create_app
from app.services.matrix import coordinate_ok, build_matrix
from app.services.route_optimization import LocalRoutes
from app.services.scheduler import fingerprint, lay_out_route
from app.services.validator import minutes, text, validate
from analysis_optimize_decision import driver, make_snapshot, visit
from conftest import commit, preview


BASELINE = '352d683'
DATA = Path('Daily Data')


def driver_rows(book):
    sheet = load_workbook(book, read_only=True, data_only=True)
    try:
        rows = iter(sheet.active.values)
        header = next(rows)
        mapping = dict(name='Driver Name', start_address='Start Address', shift_start='Shift Start',
                       shift_end='Shift End', capacity='Capacity', break_start='Break Start',
                       break_end='Break End', driving_speed_ratio='Driving Speed')
        data, issues = validate('drivers', ((i, dict(zip(header, r))) for i, r in enumerate(rows, 2)
                                            if any(text(cell) for cell in r)), mapping)
        assert not any(issue['level'] == 'blocker' for issue in issues), issues
        return {d['name']: d for d in data}
    finally:
        sheet.close()


def replay_cases():
    cases = []
    target = None
    paths = sorted((DATA / 'Routific Result').rglob('Routific solution - *.csv'))
    for path in paths:
        trip = '一' if '第一车' in path.name else '二' if '远线' in path.name else '三'
        book = DATA / '司机上传Excel表' / path.parent.name / f'{trip}车sample-drivers.xlsx'
        drivers = driver_rows(book)
        routes = defaultdict(list)
        with path.open(encoding='utf-8-sig', newline='') as stream:
            for row in csv.DictReader(stream):
                routes[row['Driver Name'].strip()].append(row)
        for name, rows in sorted(routes.items()):
            rows.sort(key=lambda r: int(r['Stop Number']))
            if not (12 <= len(rows)-2 <= 25):
                continue
            assert [rows[0]['Stop Number'], rows[-1]['Stop Number']] == ['0', '999']
            coords = [(float(r['Latitude']), float(r['Longitude'])) for r in rows]
            if not all(coordinate_ok(*coord) for coord in coords):
                continue
            d = driver(1, name, start=coords[0], end=coords[-1])
            d.update({k: v for k, v in drivers[name].items()
                      if k in {'shift_start','shift_end','speed_factor','breaks','capacity'}})
            dep = minutes(rows[0]['Arrive at'])
            visits = [visit(i, str(i), *coord, duration=int(float(row['Duration'])),
                            load=int(float(row['Load'] or 0)),
                            tw_start=minutes(row['Time window start']) if text(row['Time window start']) else None,
                            tw_end=minutes(row['Time window end']) if text(row['Time window end']) else None)
                      for i, (coord, row) in enumerate(zip(coords[1:-1], rows[1:-1]), 1)]
            snapshot = make_snapshot(2000+len(cases), visits, [d], 'geometric')
            case = (f'{path.stem} / {name}', snapshot, {1: dep}, list(range(1, len(visits)+1)))
            cases.append(case)
            if path.parent.name == '11.19' and name == 'MTL-Reda-2' and len(visits) == 19:
                target = case
    assert len(cases) >= 24 and target
    return cases[:24], target


def crossings(points):
    def turn(a, b, c):
        return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])

    legs = list(zip(points, points[1:]))
    return sum(turn(a, b, c)*turn(a, b, d) < 0 and turn(c, d, a)*turn(c, d, b) < 0
               for i, (a, b) in enumerate(legs) for c, d in legs[i+2:])


def compare(case, legacy, mode='geometric', repeats=7):
    label, source, departures, order = case
    snapshot = dict(source, project=dict(source['project'], settings={'matrix_mode': mode}))
    start = perf_counter()
    matrix = build_matrix(snapshot)
    matrix_ms = (perf_counter()-start)*1_000
    driver = snapshot['drivers'][0]
    did = driver['id']

    def run(engine_type):
        engine = engine_type(snapshot, departures, {})
        engine.matrix = matrix
        timings = []
        for _ in range(repeats):
            start = perf_counter()
            result = engine.sort(did, order)
            timings.append((perf_counter()-start)*1000)
            if len(timings) == 1:
                expected = result
            assert result == expected and sorted(result) == sorted(order)
        layout = lay_out_route(driver, result, engine.visits, engine.indices, matrix, departures[did])
        points = [(driver['start_lat'], driver['start_lng']),
                  *((engine.visits[i]['lat'], engine.visits[i]['lng']) for i in result),
                  (driver['end_lat'], driver['end_lng'])]
        return dict(order=result, fingerprint=fingerprint([dict(driver, steps=layout['steps'])]),
                    cost=engine.cost(did, result), distance_km=layout['distance_m']/1_000,
                    late_min=layout['late_min'], overtime_min=layout['overtime_min'],
                    returned_min=layout['returned_min'], crossings=crossings(points),
                    sort_ms=timings, p95_ms=sorted(timings)[math.ceil(.95*len(timings))-1])

    before, after = run(legacy), run(LocalRoutes)
    assert after['cost'] <= before['cost'] + 1e-8, (label, before['cost'], after['cost'])
    return dict(label=label, count=len(order), matrix_ms=matrix_ms, source=matrix['source'],
                mode=mode, fallback_cells=matrix['fallback_cells'], degraded=matrix['degraded'],
                matrix_digest=hashlib.sha256(repr((matrix['metres'], matrix['travel'], matrix['vehicle_travel'])).encode()).hexdigest(),
                before=before, after=after, input=dict(snapshot=snapshot, departures=departures, order=order,
                                                     weights={}, latest=None))


def api_timings(cases):
    def request(c, method, path, **kwargs):
        response = c.request(method, path, **kwargs)
        assert response.is_success, response.text
        return response.json()

    with TemporaryDirectory(prefix='chrisdispatch-route-check-') as temporary:
        url = f"sqlite:///{(Path(temporary) / 'benchmark.db').as_posix()}"
        with TestClient(create_app(url)) as client:
            rows = []
            for _, snapshot, _, order in cases:
                project = request(client, 'POST', '/api/projects', json={'name': f'Benchmark {len(order)}', 'plan_date': '2026-11-19'})
                pid = project['id']
                roster = b'Driver Name,Shift Start,Shift End,Start Address,Capacity\nBench,08:00,23:59,Depot,1000\n'
                report = preview(client, project, 'drivers.csv', roster, kind='drivers')
                response = commit(client, project, report, project['version'])
                assert response.is_success, response.text
                driver_id = request(client, 'GET', f'/api/projects/{pid}/drivers')['items'][0]['id']
                stops = ['Name,Latitude,Longitude,Duration,Load,Time window end']
                for v in snapshot['visits']:
                    close = v['tw_end']
                    stops.append(f"V{v['id']},{v['lat']},{v['lng']},{v['duration_min']},{v['load']},{close//60:02}:{close%60:02}")
                report = preview(client, project, 'stops.csv', '\n'.join(stops).encode())
                current = request(client, 'GET', f'/api/projects/{pid}')
                response = commit(client, project, report, current['version'])
                assert response.is_success, response.text
                current = request(client, 'GET', f'/api/projects/{pid}')
                draft = request(client, 'GET', f"/api/solutions/{current['current_solution']}")
                before = request(client, 'PATCH', f"/api/solutions/{draft['id']}/steps",
                                 headers={'If-Match': str(draft['project_version'])},
                                 json={'moves': [{'visit_id': v['visit_id'], 'driver_id': driver_id} for v in draft['unserved']]})
                timings = []
                for _ in range(7):
                    start = perf_counter()
                    edited = request(client, 'POST', f"/api/solutions/{before['id']}/optimize-routes",
                                     headers={'If-Match': str(before['project_version'])}, json={'driver_ids': [driver_id]})
                    timings.append((perf_counter()-start)*1000)
                    assert edited['drivers'][0]['number_of_stops'] == len(order)
                    before = request(client, 'POST', f"/api/solutions/{edited['id']}/undo",
                                     headers={'If-Match': str(edited['project_version'])})
                rows.append(dict(count=len(order), api_ms=timings, first_ms=timings[0], warm_p95_ms=max(timings[1:])))
            return rows


def main():
    namespace = {}
    exec(subprocess.check_output(['git', 'show', f'{BASELINE}:app/services/route_optimization.py']), namespace)
    legacy = namespace['LocalRoutes']
    cases, reda = replay_cases()
    report = {'baseline': BASELINE, 'inputs': 'Routific CSV replay with shift data from driver workbooks'}
    report['sample'] = [compare(case, legacy) for case in cases]
    report['reda'] = compare(reda, legacy)
    report['summary'] = {version: {key: mean(row[version][key] for row in report['sample'])
                                  for key in ('crossings', 'distance_km')}
                         for version in ('before','after')}
    report['improved'] = sum(row['after']['cost'] < row['before']['cost'] - 1e-8 for row in report['sample'])
    size_cases = []
    for n in (19, 30, 40, 80):
        points = [visit(i, str(i), 45.45+(i%13)*.002, -73.6+(i%11)*.003, duration=5,
                        tw_end=480+(i%7)*65) for i in range(1,n+1)]
        vehicle = driver(1, 'local', start=(45.4,-73.5), end=(45.41,-73.51))
        size_cases.append((f'synthetic-{n}', make_snapshot(n, points, [vehicle], 'geometric'),
                           {1: 480}, list(range(1,n+1))))
    sizes = [compare(case, legacy, repeats=15) for case in size_cases]
    report['sizes'] = sizes
    report['api'] = api_timings(size_cases)
    if OSRM_URL:
        coords = [(45.5019,-73.5674), (45.4500,-73.4600), (45.5225,-73.5820),
                  (45.4848,-73.5540), (45.4580,-73.5670), (45.5310,-73.5180)]
        points = [visit(i, str(i), *point) for i, point in enumerate(coords, 1)]
        cross = ('cross-river', make_snapshot(3000, points, [driver(1,'cross', start=(45.40021,-73.51757),
                                                                 end=(45.40021,-73.51757))], 'road'),
                 {1: 480}, list(range(1,7)))
        report['road'] = [compare(case, legacy, 'road') for case in (reda, cross)]
    Path(sys.argv[1]).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'summary': report['summary'], 'improved': report['improved'], 'reda': report['reda']['after']['crossings'],
                      'ms': [(r['count'], round(r['after']['p95_ms'],2)) for r in sizes]}, ensure_ascii=False))


if __name__ == '__main__':
    main()
