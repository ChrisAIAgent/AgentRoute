"""B1: speed_factor modeling, import semantics, precedence, snapshot fidelity and migration."""
import json
import math
from copy import deepcopy

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from app.config import ROOT
from app.db import make_engine, migrate
from app.services.manual_plan import recompute
from app.services.matrix import build_matrix, haversine_m
from app.services.optimization import needs_extended
from app.services.validator import validate
from test_solution_moves import seed

DRIVER_MAPPING = {'name': 'Driver Name', 'shift_start': 'Shift Start', 'shift_end': 'Shift End',
                  'start_address': 'Start Address', 'driving_speed_ratio': 'Driving Speed',
                  'speed_kmh': 'Speed(km/h)'}


def _driver_row(speed='', kmh=''):
    return {'Driver Name': 'D1', 'Shift Start': '08:00', 'Shift End': '20:00',
            'Start Address': 'depot', 'Driving Speed': speed, 'Speed(km/h)': kmh}


def _validate(speed='', kmh='', line=2):
    return validate('drivers', [(line, _driver_row(speed, kmh))], DRIVER_MAPPING)


def test_driving_speed_parses_factor_not_kmh():
    for raw, expected in [('1', 1.0), ('100%', 1.0), ('1.3', 1.3), ('130%', 1.3),
                          ('0.1', 0.1), ('10%', 0.1), ('1.9', 1.9), ('190%', 1.9)]:
        rows, issues = _validate(speed=raw)
        assert issues == [], (raw, issues)
        assert rows[0]['speed_factor'] == expected, raw
        assert 'speed_kmh' not in rows[0], raw


def test_driving_speed_out_of_range_reports_row_and_field():
    for raw in ['2', '5%', '0', '-1', '200%', 'abc']:
        rows, issues = _validate(speed=raw, line=7)
        assert rows[0].get('speed_factor') is None, raw
        assert any(i['level'] == 'blocker' and i['row'] == 7 and i['field'] == 'driving_speed_ratio'
                   for i in issues), (raw, issues)


def test_empty_driving_speed_defaults_to_normal():
    rows, issues = _validate(speed='')
    assert issues == []
    assert 'speed_factor' not in rows[0] and 'speed_kmh' not in rows[0]


def test_absolute_speed_column_still_kmh():
    rows, issues = _validate(kmh='52')
    assert issues == []
    assert rows[0]['speed_kmh'] == 52 and 'speed_factor' not in rows[0]


def test_both_speeds_warn_with_row_and_field():
    rows, issues = _validate(speed='130%', kmh='52', line=4)
    assert rows[0]['speed_factor'] == 1.3 and rows[0]['speed_kmh'] == 52
    assert not any(i['level'] == 'blocker' for i in issues)
    warning = next(i for i in issues if i['level'] == 'warning')
    assert warning['row'] == 4 and warning['field'] == 'driving_speed_ratio'
    assert '优先' in warning['message']
    _, default_issues = _validate(speed='100%', kmh='52')
    assert not any(i['field'] == 'driving_speed_ratio' for i in default_issues)


def _matrix_snapshot(**driver_fields):
    snapshot = {'project': {'id': 1, 'version': 0, 'depot_lat': 45.40021, 'depot_lng': -73.51757},
                'drivers': [dict({'id': 1, 'seq': 1, 'name': 'D1', 'person_key': 'P1', 'trip_seq': 1,
                                  'capacity': 20, 'start_lat': None, 'start_lng': None,
                                  'shift_start': 690, 'shift_end': 1020, 'start_address': 'depot'},
                                 **driver_fields)],
                'visits': [{'id': 1, 'name': 'V1', 'lat': 45.411, 'lng': -73.518, 'duration_min': 10,
                            'load': 2, 'tw_start': None, 'tw_end': None}]}
    return snapshot


def test_factor_scales_travel_only_and_keeps_metres():
    base = build_matrix(_matrix_snapshot())
    fast = build_matrix(_matrix_snapshot(speed_factor=1.3))
    depot, visit = (45.40021, -73.51757), (45.411, -73.518)
    expected = math.ceil(haversine_m(depot, visit, 1.30)/1000/40*60/1.3)
    assert fast['vehicle_travel'][1][1][0] == expected
    assert fast['vehicle_travel'][1][1][0] < base['travel'][1][0]
    assert fast['metres'] == base['metres']
    assert build_matrix(_matrix_snapshot(speed_factor=1.0)).get('vehicle_travel') == {}
    assert build_matrix(_matrix_snapshot()).get('vehicle_travel') == {}


def test_absolute_kmh_wins_over_factor():
    kmh_only = build_matrix(_matrix_snapshot(speed_kmh=52))
    both = build_matrix(_matrix_snapshot(speed_kmh=52, speed_factor=1.3))
    assert both['vehicle_travel'][1] == kmh_only['vehicle_travel'][1]
    pinned_base = build_matrix(_matrix_snapshot(speed_kmh=40, speed_factor=1.3))
    assert pinned_base.get('vehicle_travel') == {}


def test_matrix_cache_key_includes_factor():
    base = build_matrix(_matrix_snapshot())
    assert build_matrix(_matrix_snapshot(speed_factor=1.3)) is not base
    assert build_matrix(_matrix_snapshot(speed_factor=1.0)) is not base


def test_needs_extended_triggers_on_factor():
    assert not needs_extended(_matrix_snapshot(), {})
    assert not needs_extended(_matrix_snapshot(speed_factor=1.0), {})
    assert needs_extended(_matrix_snapshot(speed_factor=1.3), {})


def _route_snapshot(factor=None, tw_start=None, tw_end=None):
    snapshot = _matrix_snapshot()
    if factor is not None:
        snapshot['drivers'][0]['speed_factor'] = factor
    snapshot['visits'] = [dict(snapshot['visits'][0], id=i+1, name=f'V{i+1}', lat=45.411+i*.01,
                               tw_start=tw_start, tw_end=tw_end) for i in range(3)]
    return snapshot


def _plan(snapshot):
    orders = {1: [1, 2, 3]}
    return recompute(snapshot, orders, {1: 720}, [], 'test')


def test_eta_scales_travel_but_not_service():
    slow, fast = _plan(_route_snapshot())['drivers'][0], _plan(_route_snapshot(factor=1.3))['drivers'][0]
    assert [s['visit_id'] for s in slow['steps']] == [s['visit_id'] for s in fast['steps']]
    for a, b in zip(slow['steps'][1:-1], fast['steps'][1:-1]):
        assert a['finish_min'] - a['start_min'] == b['finish_min'] - b['start_min'] == 10
        assert b['arrival_min'] <= a['arrival_min']
    assert fast['steps'][-1]['arrival_min'] < slow['steps'][-1]['arrival_min']
    assert sum(s['distance_m'] for s in fast['steps']) == sum(s['distance_m'] for s in slow['steps'])


def test_earlier_arrival_adds_wait_not_earlier_service():
    slow = _plan(_route_snapshot(tw_start=900, tw_end=990))['drivers'][0]
    fast = _plan(_route_snapshot(factor=1.3, tw_start=900, tw_end=990))['drivers'][0]
    assert slow['steps'][1]['arrival_min'] < 900 and fast['steps'][1]['arrival_min'] < 900
    assert slow['steps'][1]['start_min'] == fast['steps'][1]['start_min'] == 900
    assert fast['steps'][1]['idle_min'] > slow['steps'][1]['idle_min']


def test_lateness_recomputed_with_new_arrival():
    slow = _plan(_route_snapshot(tw_end=730))['metrics']
    fast = _plan(_route_snapshot(factor=1.3, tw_end=730))['metrics']
    assert fast['late_minutes'] < slow['late_minutes']


def test_driver_patch_factor_roundtrip_and_bounds(client, project):
    created = client.post(f"/api/projects/{project['id']}/drivers",
                          json={'name': 'D1', 'start_address': 'depot', 'start_lat': 45.4, 'start_lng': -73.5,
                                'shift_start': 480, 'shift_end': 1200, 'capacity': 0},
                          headers={'If-Match': '0'}).json()
    did, version = created['item']['id'], created['version']
    assert 'speed_factor' in created['item'] and created['item']['speed_factor'] is None
    ok = client.patch(f"/api/drivers/{did}", json={'speed_factor': 1.3}, headers={'If-Match': str(version)})
    assert ok.status_code == 200, ok.text
    assert ok.json()['item']['speed_factor'] == 1.3
    version = ok.json()['version']
    for bad in (2.0, 0.05):
        assert client.patch(f"/api/drivers/{did}", json={'speed_factor': bad},
                            headers={'If-Match': str(version)}).status_code == 422
    cleared = client.patch(f"/api/drivers/{did}", json={'speed_factor': None}, headers={'If-Match': str(version)})
    assert cleared.status_code == 200 and cleared.json()['item']['speed_factor'] is None


def test_import_commit_stores_factor_and_conflict_warning(client, project):
    from conftest import preview, commit
    csv = ('Driver Name,Shift Start,Shift End,Start Address,Driving Speed,Speed(km/h)\n'
           'D1,08:00,20:00,depot,130%,\n'
           'D2,08:00,20:00,depot,130%,52\n'
           'D3,08:00,20:00,depot,,\n'
           'D4,08:00,20:00,depot,1,52\n')
    report = preview(client, project, 'drivers.csv', csv.encode(), kind='drivers')
    assert report['blockers'] == 0 and report['warnings'] == 1
    assert report['issues'][0]['row'] == 3 and report['issues'][0]['field'] == 'driving_speed_ratio'
    assert commit(client, project, report).status_code == 200
    items = {d['name']: d for d in client.get(f"/api/projects/{project['id']}/drivers").json()['items']}
    assert items['D1']['speed_factor'] == 1.3 and items['D1']['speed_kmh'] is None
    assert items['D2']['speed_factor'] == 1.3 and items['D2']['speed_kmh'] == 52
    assert items['D3']['speed_factor'] is None and items['D3']['speed_kmh'] is None
    assert items['D4']['speed_factor'] == 1.0 and items['D4']['speed_kmh'] == 52


def test_import_blocker_range_reports_row(client, project):
    from conftest import preview, commit
    csv = ('Driver Name,Shift Start,Shift End,Start Address,Driving Speed\n'
           'D9,08:00,20:00,depot,2\n')
    report = preview(client, project, 'bad.csv', csv.encode(), kind='drivers')
    assert report['blockers'] == 1
    assert report['issues'][0]['row'] == 2 and report['issues'][0]['field'] == 'driving_speed_ratio'
    assert commit(client, project, report).status_code == 422


def test_driver_speed_patch_versions_active_plan_and_keeps_history(client, project):
    import time
    before = seed(client, project)
    sid = before['id']
    did = before['drivers'][0]['id']
    csv_before = client.get(f"/api/projects/{project['id']}/export/solution").content
    patched = client.patch(f"/api/drivers/{did}", json={'speed_factor': 1.3},
                           headers={'If-Match': str(before['project_version'])})
    assert patched.status_code == 200, patched.text
    old = client.get(f"/api/solutions/{sid}").json()
    assert old['drivers'] == before['drivers']
    assert old['metrics'] == before['metrics']
    assert old['speed_sources'][str(did)]['effective'] == 'default'
    state = client.get(f"/api/projects/{project['id']}").json()
    active = client.get(f"/api/solutions/{state['current_solution']}").json()
    assert active['id'] != sid and active['version_no'] == before['version_no'] + 1
    assert active['drivers'][0]['speed_factor'] == 1.3
    assert active['speed_sources'][str(did)] == {'speed_kmh': None, 'speed_factor': 1.3, 'effective': 'factor'}
    edited = client.post(f"/api/solutions/{active['id']}/optimize-routes", json={'driver_ids': [did]},
                         headers={'If-Match': str(active['project_version'])})
    assert edited.status_code == 200, edited.text
    assert edited.json()['speed_sources'][str(did)]['effective'] == 'factor'
    started = client.post(f"/api/projects/{project['id']}/solve",
                          json={'options': {'time_limit_s': 1, 'first_solution_s': .3}})
    assert started.status_code == 202, started.text
    for _ in range(500):
        job = client.get(f"/api/jobs/{started.json()['job_id']}").json()
        if job['state'] in ('succeeded', 'failed', 'cancelled'):
            break
        time.sleep(.02)
    assert job['state'] == 'succeeded', job
    new = client.get(f"/api/solutions/{job['result']['solution_id']}").json()
    assert new['version_no'] == before['version_no']+3
    assert new['speed_sources'][str(did)] == {'speed_kmh': None, 'speed_factor': 1.3, 'effective': 'factor'}
    assert all(new['speed_sources'][str(d['id'])]['effective'] == 'default'
               for d in new['drivers'][1:])
    old = client.get(f"/api/solutions/{sid}").json()
    assert old['drivers'] == before['drivers']
    assert old['speed_sources'][str(did)]['effective'] == 'default'
    reverted = client.post(f"/api/solutions/{new['id']}/revert-to-solved",
                           headers={'If-Match': str(new['project_version'])})
    assert reverted.status_code == 200, reverted.text
    assert reverted.json()['id'] == sid
    assert client.get(f"/api/projects/{project['id']}/export/solution").content == csv_before


def _upgrade(engine, target):
    config = Config(str(ROOT / 'alembic.ini'))
    config.set_main_option('script_location', str(ROOT / 'migrations'))
    with engine.begin() as connection:
        config.attributes['connection'] = connection
        command.upgrade(config, target)


def test_migration_fresh_and_repeat_startup(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'fresh.db').as_posix()}")
    migrate(engine)
    columns = {c['name']: c for c in inspect(engine).get_columns('driver')}
    assert 'speed_factor' in columns and columns['speed_factor']['nullable']
    migrate(engine)
    assert inspect(engine).get_columns('driver')


def test_migration_removes_archived_inputs_and_related_history(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'archived.db').as_posix()}")
    _upgrade(engine, '0021')
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO project (id,name,plan_date,timezone,distance_unit,export_prefix,options,settings,"
            "version,depot_lat,depot_lng,active_solution_id,created_at,updated_at) "
            "VALUES (1,'archives','2026-11-17','America/Toronto','km','Routific','{}','{}',1,45.4,-73.5,1,'t','t')"))
        for driver_id, archived in ((1, 0), (2, 1)):
            connection.execute(text(
                "INSERT INTO driver (id,project_id,seq,name,person_key,trip_seq,capacity,shift_start,shift_end,"
                "start_address,locked,breaks,dispatch_status,is_placeholder,archived) "
                "VALUES (:id,1,:seq,:name,:name,1,10,480,1200,'depot',0,'[]','WAITING_FOR_DISPATCH',0,:archived)"),
                {'id': driver_id, 'seq': driver_id, 'name': f'D{driver_id}', 'archived': archived})
        for visit_id, archived in ((1, 0), (2, 1)):
            connection.execute(text(
                "INSERT INTO visit (id,project_id,name,address,duration_min,load,custom_notes,geocode_state,archived) "
                "VALUES (:id,1,:name,'address',10,0,'{}','manual',:archived)"),
                {'id': visit_id, 'name': f'V{visit_id}', 'archived': archived})
        snapshot = {'project': {'id': 1}, 'drivers': [{'id': 1}, {'id': 2}], 'visits': [{'id': 1}, {'id': 2}]}
        connection.execute(text(
            "INSERT INTO solution (id,project_id,version_no,status,solver,metrics,options,unserved,fingerprint,created_at) "
            "VALUES (1,1,1,'edited','ortools','{}',:options,'[]','','t')"),
            {'options': json.dumps({'_snapshot': snapshot})})
        connection.execute(text(
            "INSERT INTO step (id,solution_id,driver_id,visit_id,stop_number,seq,arrival_min,idle_min) "
            "VALUES (1,1,2,2,1,1,0,0)"))
        connection.execute(text(
            "INSERT INTO step (id,solution_id,driver_id,visit_id,stop_number,seq,arrival_min,idle_min) "
            "VALUES (2,1,1,2,1,2,0,0)"))
        connection.execute(text(
            "INSERT INTO plan_edit (id,project_id,version,account,before_solution,after_solution,resources) "
            "VALUES (1,1,1,'local',1,1,'[]')"))
        connection.execute(text(
            "INSERT INTO engine_review (id,project_id,snapshot) VALUES ('review',1,:snapshot)"),
            {'snapshot': json.dumps({'solution_id': 1, 'routes': [
                {'driver_id': 2, 'exported': {'stops': [{'id': 2}]}}
            ]})})
        connection.execute(text(
            "INSERT INTO tac_conversation (id,project_id,driver_id,created_at,updated_at) "
            "VALUES ('conversation',1,2,'t','t')"))
        connection.execute(text(
            "INSERT INTO tac_message (id,conversation_id,role,content,created_at) "
            "VALUES (1,'conversation','user','x','t')"))
        connection.execute(text(
            "INSERT INTO tac_run (id,project_id,conversation_id,driver_id,solution_id,project_version,instruction,created_at,updated_at) "
            "VALUES ('run',1,'conversation',2,1,1,'x','t','t')"))
        connection.execute(text(
            "INSERT INTO tac_event (id,run_id,seq,phase,created_at) VALUES (1,'run',1,'accepted','t')"))
        connection.execute(text(
            "INSERT INTO tac_route_choice (run_id,user_key,city,project_id,payload_json,created_at) "
            "VALUES ('run','local','Montreal',1,:payload,'t')"),
            {'payload': json.dumps({'solution_id': 1, 'saved': {'id': 1}})})
        connection.execute(text(
            "INSERT INTO tac_route_snapshot (project_id,plan_date,driver_id,initial_json) VALUES (1,'2026-11-17',2,'{}')"))
        connection.execute(text(
            "INSERT INTO tac_route_snapshot (project_id,plan_date,driver_id,initial_json) VALUES (1,'2026-11-17',1,'{}')"))
        connection.execute(text(
            "INSERT INTO tac_export_observation (project_id,plan_date,download_version,driver_id,status,final_json) "
            "VALUES (1,'2026-11-17',1,2,'accepted','{}')"))
        connection.execute(text(
            "INSERT INTO tac_export_observation (project_id,plan_date,download_version,driver_id,status,final_json) "
            "VALUES (1,'2026-11-17',1,1,'accepted','{}')"))

    _upgrade(engine, 'head')
    with engine.connect() as connection:
        driver_columns = {column['name'] for column in inspect(engine).get_columns('driver')}
        visit_columns = {column['name'] for column in inspect(engine).get_columns('visit')}
        assert 'archived' not in driver_columns and 'archived' not in visit_columns
        assert connection.execute(text('SELECT id FROM driver')).scalars().all() == [1]
        assert connection.execute(text('SELECT id FROM visit')).scalars().all() == [1]
        for table in ('solution', 'step', 'plan_edit', 'engine_review', 'tac_conversation',
                      'tac_message', 'tac_run', 'tac_event', 'tac_route_choice',
                      'tac_route_snapshot', 'tac_export_observation'):
            assert connection.execute(text(f'SELECT count(*) FROM {table}')).scalar() == 0, table
        assert connection.execute(text('SELECT active_solution_id FROM project WHERE id=1')).scalar() is None


@pytest.mark.parametrize('foreign_keys', ['ON', 'OFF'], ids=['foreign-keys-on', 'foreign-keys-off'])
def test_migration_switches_active_solution_before_deleting_archived_history(tmp_path, foreign_keys):
    engine = make_engine(f"sqlite:///{(tmp_path / f'active-{foreign_keys}.db').as_posix()}")
    _upgrade(engine, '0021')
    with engine.begin() as connection:
        assert connection.execute(text('PRAGMA foreign_keys')).scalar() == 1
        connection.execute(text(f'PRAGMA foreign_keys={foreign_keys}'))
        connection.execute(text(
            "INSERT INTO project (id,name,plan_date,timezone,distance_unit,export_prefix,options,settings,"
            "version,depot_lat,depot_lng,active_solution_id,created_at,updated_at) "
            "VALUES (1,'archives','2026-11-17','America/Toronto','km','Routific','{}','{}',1,45.4,-73.5,1,'t','t')"))
        connection.execute(text(
            "INSERT INTO driver (id,project_id,seq,name,person_key,trip_seq,capacity,shift_start,shift_end,"
            "start_address,locked,breaks,dispatch_status,is_placeholder,archived) "
            "VALUES (1,1,1,'D1','D1',1,10,480,1200,'depot',0,'[]','WAITING_FOR_DISPATCH',0,0)"))
        connection.execute(text(
            "INSERT INTO visit (id,project_id,name,address,duration_min,load,custom_notes,geocode_state,archived) "
            "VALUES (1,1,'V1','address',10,0,'{}','manual',0)"))
        for solution_id, version_no, snapshot in (
                (1, 3, {'drivers': [{'id': 1}], 'visits': [{'id': 2}]}),
                (2, 2, {'drivers': [{'id': 1}], 'visits': [{'id': 1}]})):
            connection.execute(text(
                "INSERT INTO solution (id,project_id,version_no,status,solver,metrics,options,unserved,fingerprint,created_at) "
                "VALUES (:id,1,:version,'edited','ortools','{}',:options,'[]','','t')"),
                {'id': solution_id, 'version': version_no,
                 'options': json.dumps({'_snapshot': snapshot})})
        for step_id, solution_id in ((1, 1), (2, 2)):
            connection.execute(text(
                "INSERT INTO step (id,solution_id,driver_id,visit_id,stop_number,seq,arrival_min,idle_min) "
                "VALUES (:id,:solution,1,1,1,1,0,0)"), {'id': step_id, 'solution': solution_id})
        connection.execute(text(
            "INSERT INTO driver (id,project_id,seq,name,person_key,trip_seq,capacity,shift_start,shift_end,"
            "start_address,locked,breaks,dispatch_status,is_placeholder,archived) "
            "VALUES (2,1,2,'D2','D2',1,10,480,1200,'depot',0,'[]','WAITING_FOR_DISPATCH',0,1)"))
        connection.execute(text(
            "INSERT INTO visit (id,project_id,name,address,duration_min,load,custom_notes,geocode_state,archived) "
            "VALUES (2,1,'V2','address',10,0,'{}','manual',1)"))
        assert connection.execute(text('PRAGMA foreign_keys')).scalar() == (1 if foreign_keys == 'ON' else 0)

    _upgrade(engine, 'head')
    with engine.connect() as connection:
        assert connection.execute(text('SELECT active_solution_id FROM project WHERE id=1')).scalar() == 2
        assert connection.execute(text('SELECT id FROM solution')).scalars().all() == [2]
        assert connection.execute(text('SELECT id, solution_id FROM step')).all() == [(2, 2)]
        assert connection.execute(text('SELECT id FROM driver')).scalars().all() == [1]
        assert connection.execute(text('SELECT id FROM visit')).scalars().all() == [1]
        driver_columns = {column['name'] for column in inspect(engine).get_columns('driver')}
        visit_columns = {column['name'] for column in inspect(engine).get_columns('visit')}
        assert 'archived' not in driver_columns and 'archived' not in visit_columns
        assert connection.execute(text('PRAGMA foreign_key_check')).all() == []


def test_migration_old_db_keeps_kmh_and_does_not_infer_factor(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    _upgrade(engine, '0010')
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO project (name,plan_date,timezone,distance_unit,export_prefix,options,settings,"
            "version,depot_lat,depot_lng,created_at,updated_at) "
            "VALUES ('old','2026-11-17','America/Toronto','km','Routific','{}','{}',0,45.4,-73.5,'t','t')"))
        connection.execute(text(
            "INSERT INTO driver (project_id,seq,name,person_key,trip_seq,capacity,shift_start,shift_end,"
            "start_address,locked,breaks,speed_kmh,dispatch_status,is_placeholder) "
            "VALUES (1,1,'OLD','OLD',1,0,480,1200,'depot',0,'[]',52,'WAITING_FOR_DISPATCH',0)"))
    _upgrade(engine, 'head')
    with engine.connect() as connection:
        row = connection.execute(text("SELECT speed_kmh, speed_factor FROM driver WHERE name='OLD'")).one()
    assert tuple(row) == (52, None)
    _upgrade(engine, 'head')
    with engine.connect() as connection:
        row = connection.execute(text("SELECT speed_kmh, speed_factor FROM driver WHERE name='OLD'")).one()
        version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
    assert tuple(row) == (52, None) and version == ScriptDirectory(str(ROOT / 'migrations')).get_current_head()