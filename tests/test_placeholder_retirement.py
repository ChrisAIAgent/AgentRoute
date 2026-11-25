"""ADR-021 retirement: 挂单号 is a regular vehicle in imports, stored flags, historical snapshots and export.

Run: python -m pytest tests/test_placeholder_retirement.py -q
"""
import csv
import io
import json
import sys
from pathlib import Path

import pytest
from sqlalchemy import func, select

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
from regression_exports import BUSINESS, from_baseline, minute

from app.models import Driver, Project, Solution, Step, Visit
from app.services.exporter import rows_for
from app.services.projects import get_project, serialize
from app.services.solution_edits import move, navigate, optimize_selection, persist, swap
from app.services.solutions import read_solution
from conftest import commit, preview, xlsx

GOLDEN = ROOT / 'tests/fixtures/golden/Routific solution - 11.17蒙特利尔远线 - 2026-11-17.csv'
DAILY = ROOT / 'data/acceptance/m6b/daily/Routific solution - Gate5 Daily 2026-11-18T11-34-16-524Z - 2026-11-17.csv'

# 基线文件含真实业务数据，不随仓库分发（见 .gitignore）。缺失时跳过依赖它的用例。
requires_golden = pytest.mark.skipif(
    not GOLDEN.is_file(), reason='本地契约基线缺失：tests/fixtures/golden/ 不随仓库分发')
requires_daily = pytest.mark.skipif(
    not DAILY.is_file(), reason='本地历史快照缺失：data/ 不随仓库分发')
HOLDER = 'MTL-挂单号1'
STEP_FIELDS = ('visit_id', 'stop_number', 'seq', 'arrival_min', 'start_min', 'finish_min', 'idle_min', 'distance_m', 'load')


def clock(minutes):
    return '' if minutes is None else f'{minutes // 60:02d}:{minutes % 60:02d}'


def golden_plan():
    project, plan, visits, rows = from_baseline(GOLDEN)
    return project, plan, visits, rows


def store_plan(db, pid, plan, visits, *, placeholder_flag, legacy=False):
    """Save a replayed historical plan verbatim; no recompute, no re-solve."""
    drivers = []
    for d in plan['drivers']:
        row = Driver(project_id=pid, seq=d['seq'], name=d['name'], person_key=d['name'], capacity=d.get('capacity') or 0,
                     shift_start=d['shift_start'] or 690, shift_end=d['shift_end'] or 1020,
                     start_address=d['start_address'], start_lat=d.get('start_lat'), start_lng=d.get('start_lng'),
                     is_placeholder=placeholder_flag if d['name'] == HOLDER else 0)
        db.add(row)
        db.flush()
        d['id'] = row.id
        drivers.append(row)
    for v in visits:
        db.add(Visit(project_id=pid, name=v['name'], address=v['address'], location_name=v['location_name'],
                     street=v.get('street'), city=v.get('city'), state=v.get('state'), zip=v.get('zip'),
                     lat=float(v['lat']) if v['lat'] else None, lng=float(v['lng']) if v['lng'] else None,
                     tw_start=v['tw_start'], tw_end=v['tw_end'], duration_min=v['duration_min'], load=v['load'],
                     phone=v.get('phone'), email=v.get('email'), types=v.get('types'), notes=v.get('notes'),
                     notes2=v.get('notes2'), photo_url=v.get('photo_url'),
                     custom_notes=json.dumps(v['custom_notes'], ensure_ascii=False), geocode_state='ok'))
    db.flush()
    snapshot_drivers = []
    for d, row in zip(plan['drivers'], drivers):
        entry = dict(id=row.id, seq=row.seq, name=row.name, person_key=row.name, capacity=row.capacity,
                     shift_start=row.shift_start, shift_end=row.shift_end, start_address=row.start_address,
                     start_lat=float(row.start_lat) if row.start_lat is not None else None,
                     start_lng=float(row.start_lng) if row.start_lng is not None else None, locked=0, phone=None)
        if not legacy:
            entry['is_placeholder'] = placeholder_flag if row.name == HOLDER else 0
        snapshot_drivers.append(entry)
    snapshot = {'project': serialize(get_project(db, pid)), 'drivers': snapshot_drivers,
                'visits': [dict(v, id=i + 1, lat=float(v['lat']) if v['lat'] else None,
                                lng=float(v['lng']) if v['lng'] else None) for i, v in enumerate(visits)]}
    by_name = {v['name']: i + 1 for i, v in enumerate(visits)}
    metrics = {'solver_version': 'golden-replay', 'total_distance_km': 0.0, 'total_time_min': 0,
               'vehicles_used': len(drivers), 'unserved': 0, 'late_count': 0, 'late_minutes': 0, 'overtime_minutes': 0}
    out_drivers = []
    for d, entry in zip(plan['drivers'], snapshot_drivers):
        steps = []
        for s in d['steps']:
            step = {k: s.get(k) for k in STEP_FIELDS}
            if step['visit_id'] is not None:
                step['visit_id'] = by_name[s['visit']['name']]
            steps.append(step)
        out_drivers.append(dict(entry, steps=steps, number_of_stops=sum(s['visit_id'] is not None for s in steps),
                                total_load=sum(s['load'] or 0 for s in steps)))
        metrics['total_distance_km'] += sum(s['distance_m'] or 0 for s in steps) / 1000
        if steps:
            metrics['total_time_min'] += steps[-1]['arrival_min'] - steps[0]['arrival_min']
    plan_out = {'drivers': out_drivers, 'unserved': [], 'metrics': metrics, 'timeline': None, 'warnings': [],
                'fingerprint': 'golden-replay'}
    row = persist(db, snapshot, {}, plan_out, 1, 'solved', (db.scalar(select(func.max(Solution.id))) or 0) + 1)
    db.flush()
    return row.id, metrics


def holder_rows(tables):
    columns = tables['solution']['columns']
    return [dict(zip(columns, r)) for r in tables['solution']['rows'] if r[0] == HOLDER]


def assert_twenty_stops(tables, original):
    rows = holder_rows(tables)
    expected = [r for r in original if r['Driver Name'] == HOLDER]
    assert len(rows) == 22, f'holder keeps depot + 20 stops + depot: {len(rows)}'
    assert [r['Stop Number'] for r in rows] == ['0'] + [str(i) for i in range(1, 21)] + ['999']
    assert rows[20]['Visit Name'] == '999170307', 'stop 20 is 999170307'
    assert [r['Visit Name'] for r in rows[1:21]] == [r['Visit Name'] for r in expected[1:21]], 'the 20 order IDs keep their order'
    columns = tables['solution']['columns']
    for actual, reference in zip(rows, expected):
        for index in BUSINESS:
            key = columns[index]
            assert actual[key] == reference[key], f'{key}: {actual[key]!r} != {reference[key]!r}'
        for key in ('Arrive at', 'Start at', 'Finish by'):
            if key != 'Arrive at' and actual['Stop Number'] in ('0', '999'):
                continue  # frozen contract: depot rows carry no service start/finish
            assert actual[key] == clock(minute(reference[key])), f'{key} must not blank for a regular vehicle: {actual[key]!r}'
        assert actual['Arrive at'] != '', 'arrival time is filled for 挂单号'
        if reference['Distance(km)']:
            assert abs(float(actual['Distance(km)']) - float(reference['Distance(km)'])) < 1e-6
    summary = [r for r in tables['summary']['rows'] if r[0] == HOLDER][0]
    assert summary[1] == '360' and summary[3] == '20'
    assert abs(float(summary[2]) - 47.9483) < 1e-6, f'summary distance 47.9483 km: {summary[2]}'


@requires_golden
def test_golden_replay_export_contract():
    project, plan, visits, original = golden_plan()
    assert_twenty_stops(rows_for(project, plan), original)


@requires_golden
@pytest.mark.parametrize('legacy', [False, True])
def test_historical_snapshot_keeps_holder_route(client, project, legacy):
    pid = project['id']
    _, plan, visits, original = golden_plan()
    with client.app.state.sessions() as db:
        sid, metrics = store_plan(db, pid, plan, visits, placeholder_flag=1, legacy=legacy)
        db.commit()
    with client.app.state.sessions() as db:
        read = read_solution(db, sid)
        holder = next(d for d in read['drivers'] if d['name'] == HOLDER)
        assert not holder.get('is_placeholder'), 'saved/legacy placeholder flag is retired on read'
        assert len(holder['steps']) == 22, 'the 20 stops are not parked into unserved'
        assert read['unserved'] == []
        assert read['metrics'] == metrics, 'stored metrics are neither subtracted nor guessed'
        assert read['solution_id'] == sid and read['version_no'] == 1
        assert_twenty_stops(rows_for(serialize(get_project(db, pid)), read), original)
        db.commit()
    response = client.get(f'/api/projects/{pid}/export/preview')
    assert response.status_code == 200, response.text
    preview_body = response.json()
    assert preview_body['solution_id'] == sid and preview_body['version_no'] == 1
    holder_preview = [r for r in preview_body['formats']['solution']['rows'] if r[0] == HOLDER]
    assert all(r[13] != '' for r in holder_preview), 'export preview fills arrival for the holder'


@requires_golden
def test_legacy_flag_fix_is_idempotent_and_preserves_identity(client, project):
    from app.services import placeholders
    pid = project['id']
    _, plan, visits, _ = golden_plan()
    with client.app.state.sessions() as db:
        sid, _ = store_plan(db, pid, plan, visits, placeholder_flag=1)
        holder = db.scalar(select(Driver).where(Driver.project_id == pid, Driver.name == HOLDER))
        holder.capacity, holder.locked, holder.seq = 77, 1, 5
        holder.shift_start, holder.shift_end = 660, 1080
        db.get(Project, pid).settings = json.dumps({'placeholder_driver_pattern': '挂单号'}, ensure_ascii=False)
        db.commit()
        before = {c.name: getattr(holder, c.name) for c in Driver.__table__.columns if c.name != 'is_placeholder'}
        snapshot_before = db.get(Solution, sid).options
    with client.app.state.sessions() as db:
        placeholders.retire_legacy_flags(db)
        db.commit()
    with client.app.state.sessions() as db:
        holder = db.scalar(select(Driver).where(Driver.project_id == pid, Driver.name == HOLDER))
        assert holder.is_placeholder == 0
        after = {c.name: getattr(holder, c.name) for c in Driver.__table__.columns if c.name != 'is_placeholder'}
        assert after == before, 'ID, seq, capacity, shift and lock survive the fix'
        assert json.loads(db.get(Project, pid).settings)['placeholder_driver_pattern'] == ''
        assert db.get(Solution, sid).options == snapshot_before, 'history is not rewritten'
        placeholders.retire_legacy_flags(db)
        db.commit()
    with client.app.state.sessions() as db:
        holder = db.scalar(select(Driver).where(Driver.project_id == pid, Driver.name == HOLDER))
        assert holder.is_placeholder == 0
        assert {c.name: getattr(holder, c.name) for c in Driver.__table__.columns if c.name != 'is_placeholder'} == before
        read = read_solution(db, sid)
        assert len(next(d for d in read['drivers'] if d['name'] == HOLDER)['steps']) == 22


def test_explicit_other_pattern_keeps_working(client, project):
    pid = project['id']
    response = client.patch(f'/api/projects/{pid}/settings', json={'placeholder_driver_pattern': '虚拟'},
                            headers={'If-Match': str(project['version'])})
    assert response.status_code == 200, response.text
    content = xlsx([['Driver Name', 'Shift Start', 'Shift End', 'Start Address'],
                    [HOLDER, '11:30', '18:00', 'depot'], ['虚拟车A', '11:30', '18:00', 'depot']])
    report = preview(client, project, 'drivers.xlsx', content, kind='drivers')
    flags = {name: int(any(i['level'] == 'info' and i['message'].startswith(f'{name}：占位') for i in report['issues']))
             for name in (HOLDER, '虚拟车A')}
    assert flags == {HOLDER: 0, '虚拟车A': 1}, f'preview flags: {flags}'
    result = commit(client, project, report, version=project['version'] + 1)
    assert result.status_code == 200, result.text
    with client.app.state.sessions() as db:
        stored = {d.name: d.is_placeholder for d in db.scalars(select(Driver).where(Driver.project_id == pid))}
    assert stored == flags, 'preview and commit agree'


@pytest.mark.parametrize('saved_pattern', [None, '挂单号'])
def test_new_and_old_project_import_holder_as_regular(client, project, saved_pattern):
    pid = project['id']
    if saved_pattern is not None:
        with client.app.state.sessions() as db:
            db.get(Project, pid).settings = json.dumps({'placeholder_driver_pattern': saved_pattern}, ensure_ascii=False)
            db.commit()
    content = xlsx([['Driver Name', 'Shift Start', 'Shift End', 'Start Address'],
                    [HOLDER, '11:30', '18:00', 'depot'], ['MTL-Regular-2', '11:30', '18:00', 'depot']])
    report = preview(client, project, 'drivers.xlsx', content, kind='drivers')
    assert not [i for i in report['issues'] if i['level'] == 'info' and '占位' in i['message']], report['issues']
    version = project['version']
    result = commit(client, project, report, version=version)
    assert result.status_code == 200, result.text
    with client.app.state.sessions() as db:
        assert all(d.is_placeholder == 0 for d in db.scalars(select(Driver).where(Driver.project_id == pid)))


@requires_golden
def test_holder_accepts_edits_and_optimize(client, project):
    pid = project['id']
    _, plan, visits, _ = golden_plan()
    with client.app.state.sessions() as db:
        sid, _ = store_plan(db, pid, plan, visits, placeholder_flag=1)
        db.commit()
    with client.app.state.sessions() as db:
        read = read_solution(db, sid)
        holder = next(d for d in read['drivers'] if d['name'] == HOLDER)
        other = next(d for d in read['drivers'] if d['name'] != HOLDER and d['number_of_stops'])
        moving = holder['steps'][5]['visit_id']
        holder_id, other_id, other_stops = holder['id'], other['id'], other['number_of_stops']
        version = get_project(db, pid).version
    with client.app.state.sessions() as db:
        after = move(db, sid, [{'visit_id': moving, 'driver_id': other_id, 'position': 1}], str(version))
        other_after = next(d for d in after['drivers'] if d['id'] == other_id)
        assert other_after['steps'][1]['visit_id'] == moving
        assert next(d for d in after['drivers'] if d['id'] == holder_id)['number_of_stops'] == 19
        untouched = {d['id']: [s['visit_id'] for s in d['steps']] for d in after['drivers'] if d['id'] != holder_id}
        version = get_project(db, pid).version
    with client.app.state.sessions() as db:
        optimized = optimize_selection(db, after['solution_id'], [holder_id], str(version))
        assert {d['id']: [s['visit_id'] for s in d['steps']] for d in optimized['drivers'] if d['id'] != holder_id} == untouched
        version = get_project(db, pid).version
    with client.app.state.sessions() as db:
        swapped = swap(db, optimized['solution_id'], holder_id, other_id, str(version))
        assert next(d for d in swapped['drivers'] if d['id'] == holder_id)['number_of_stops'] == other_stops + 1
        version = get_project(db, pid).version
    with client.app.state.sessions() as db:
        undone = navigate(db, swapped['solution_id'], 'undo', str(version))
        assert undone['solution_id'] == optimized['solution_id']


def test_zero_stop_holder_is_a_regular_empty_vehicle(client, project):
    pid = project['id']
    with client.app.state.sessions() as db:
        driver = Driver(project_id=pid, seq=1, name=HOLDER, person_key=HOLDER, capacity=10,
                        shift_start=690, shift_end=1020, start_address='depot', is_placeholder=1)
        db.add(driver)
        db.flush()
        snapshot = {'project': serialize(get_project(db, pid)),
                    'drivers': [dict(id=driver.id, seq=1, name=HOLDER, person_key=HOLDER, capacity=10,
                                     shift_start=690, shift_end=1020, start_address='depot', is_placeholder=1)],
                    'visits': []}
        steps = [dict(visit_id=None, stop_number=0, seq=0, arrival_min=690, start_min=None, finish_min=None,
                      idle_min=0, distance_m=0, load=None),
                 dict(visit_id=None, stop_number=999, seq=1, arrival_min=690, start_min=None, finish_min=None,
                      idle_min=0, distance_m=0, load=None)]
        plan = {'drivers': [dict(snapshot['drivers'][0], steps=steps, number_of_stops=0, total_load=0)],
                'unserved': [], 'timeline': None, 'warnings': [], 'fingerprint': 'empty',
                'metrics': {'solver_version': 'empty-replay', 'total_distance_km': 0, 'total_time_min': 0,
                            'vehicles_used': 1, 'unserved': 0, 'late_count': 0, 'late_minutes': 0, 'overtime_minutes': 0}}
        row = persist(db, snapshot, {}, plan, 1, 'solved', 90001)
        db.commit()
        sid = row.id
    with client.app.state.sessions() as db:
        read = read_solution(db, sid)
        holder = read['drivers'][0]
        assert not holder.get('is_placeholder')
        assert [s['stop_number'] for s in holder['steps']] == [0, 999]
        tables = rows_for(serialize(get_project(db, pid)), read)
        rows = holder_rows(tables)
        assert len(rows) == 2 and all(r['Arrive at'] == '11:30' for r in rows), rows
        assert tables['summary']['rows'] == [[HOLDER, '0', '0', '0']]


@requires_daily
def test_historical_third_car_blank_arrival_recovery_basis():
    """The old export blanked the holder's depot Arrive at; the saved plan still holds the original minutes."""
    if not DAILY.is_file():
        pytest.skip('historical daily export not present locally')
    with DAILY.open(encoding='utf-8-sig', newline='') as source:
        rows = [r for r in csv.DictReader(source) if r['Driver Name'] == HOLDER]
    saved = json.loads((DAILY.parent / 'final-solution.json').read_text(encoding='utf-8'))
    holder = next(d for d in saved['drivers'] if d['name'] == HOLDER)
    assert [r['Stop Number'] for r in rows] == ['0', '999']
    affected = [r['Stop Number'] for r in rows if r['Arrive at'] == '']
    assert affected == ['0', '999'], 'the pre-fix export blanked both depot arrivals'
    basis = [s['arrival_min'] for s in holder['steps']]
    assert basis == [holder['shift_start'], holder['shift_start']], 'departure equals shift start in the saved plan'
    assert all(s['visit_id'] is None for s in holder['steps'])
    print(json.dumps({'affected_fields': ['Arrive at@Stop 0', 'Arrive at@Stop 999'],
                      'recovery_basis': 'saved plan step arrival_min == driver shift_start', 'minutes': basis}, ensure_ascii=False))