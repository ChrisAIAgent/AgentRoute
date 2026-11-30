import json
from unittest.mock import Mock

import pytest

from app.models import Driver, Solution
from app.services import settings
from conftest import commit, preview


@pytest.fixture
def planned(client, project):
    pid = project['id']
    base = f'/api/projects/{pid}'
    drivers = preview(client, project, 'drivers.csv', (
        'Driver Name,Capacity,Shift Start,Shift End\n'
        'One,100,08:00,20:00\n'
        'Two,100,08:00,20:00\n'
    ).encode(), 'drivers')
    assert commit(client, project, drivers).is_success
    stops = preview(client, project, 'stops.csv', (
        'Name,Address,Latitude,Longitude,Duration,Load\n'
        'A,Stop A,45.401,-73.518,60,25\n'
        'B,Stop B,45.402,-73.519,10,1\n'
    ).encode())
    assert commit(client, project, stops, 1).is_success

    def project_state():
        return client.get(base).json()

    def active():
        return client.get(f"/api/solutions/{project_state()['current_solution']}").json()

    current = active()
    first, second = current['drivers']
    moved = client.patch(
        f"/api/solutions/{current['id']}/steps",
        json={'moves': [{'visit_id': current['unserved'][0]['visit_id'], 'driver_id': first['id']}]},
        headers={'If-Match': str(current['project_version'])},
    )
    assert moved.is_success, moved.text
    return {
        'base': base, 'project_state': project_state, 'active': active,
        'first': first['id'], 'second': second['id'],
    }


def patch_driver(client, planned, did, **values):
    return client.patch(
        f"/api/drivers/{did}", json=values,
        headers={'If-Match': str(planned['project_state']()['version'])},
    )


def step_data(driver):
    return [{key: value for key, value in step.items() if key not in ('id', 'solution_id')}
            for step in driver['steps']]


def saved_snapshot(client, planned):
    sid = planned['project_state']()['current_solution']
    with client.app.state.sessions() as db:
        return json.loads(db.get(Solution, sid).options)['_snapshot']


def test_capacity_patch_recomputes_warnings_with_retained_layout(client, planned, monkeypatch):
    matrix = Mock(side_effect=AssertionError('capacity must not build a road matrix'))
    monkeypatch.setattr(settings, 'build_matrix', matrix)
    before = planned['active']()

    response = patch_driver(client, planned, planned['first'], capacity=20)
    assert response.is_success, response.text
    matrix.assert_not_called()
    after = planned['active']()
    assert after['id'] != before['id']
    assert after['drivers'][0]['capacity'] == 20
    warning = next(w for w in after['warnings'] if w['code'] == 'OVER_CAPACITY')
    assert warning == {'code': 'OVER_CAPACITY', 'driver_id': planned['first'], 'load': 25, 'capacity': 20}
    assert after['metrics']['matrix_mode'] == 'retained'
    assert not after['metrics']['feasible']
    assert step_data(after['drivers'][0]) == step_data(before['drivers'][0])
    assert step_data(after['drivers'][1]) == step_data(before['drivers'][1])
    saved = saved_snapshot(client, planned)
    assert next(d for d in saved['drivers'] if d['id'] == planned['first'])['capacity'] == 20


def test_shift_end_patch_recalculates_overtime_without_matrix(client, planned, monkeypatch):
    build_matrix = Mock(side_effect=AssertionError('shift_end must not build a road matrix'))
    monkeypatch.setattr(settings, 'build_matrix', build_matrix)
    before = planned['active']()

    response = patch_driver(client, planned, planned['first'], shift_end=500)
    assert response.is_success, response.text
    build_matrix.assert_not_called()
    after = planned['active']()
    assert after['id'] != before['id']
    driver = after['drivers'][0]
    assert driver['shift_end'] == 500
    returned = driver['steps'][-1]['arrival_min']
    assert returned > 500
    warning = next(w for w in after['warnings'] if w['code'] == 'OVERTIME')
    assert warning == {'code': 'OVERTIME', 'driver_id': planned['first'],
                       'overtime_min': returned - 500}
    assert after['metrics']['overtime_minutes'] >= returned - 500
    assert after['metrics']['matrix_mode'] == 'retained'
    assert step_data(after['drivers'][1]) == step_data(before['drivers'][1])
    saved = saved_snapshot(client, planned)
    assert next(d for d in saved['drivers'] if d['id'] == planned['first'])['shift_end'] == 500


def test_speed_and_breaks_patch_sync_snapshot_using_model_types(client, planned):
    response = patch_driver(client, planned, planned['first'], speed_kmh=30, speed_factor=1.25)
    assert response.is_success, response.text
    active = planned['active']()
    assert active['drivers'][0]['speed_kmh'] == 30
    assert active['drivers'][0]['speed_factor'] == 1.25
    saved = saved_snapshot(client, planned)
    saved_driver = next(d for d in saved['drivers'] if d['id'] == planned['first'])
    assert saved_driver['speed_kmh'] == 30
    assert saved_driver['speed_factor'] == 1.25

    breaks = [{'start': 510, 'end': 520, 'duration_min': 10}]
    response = patch_driver(client, planned, planned['first'], breaks=breaks)
    assert response.is_success, response.text
    assert isinstance(response.json()['item']['breaks'], str)
    assert json.loads(response.json()['item']['breaks']) == breaks
    saved_driver = next(d for d in saved_snapshot(client, planned)['drivers'] if d['id'] == planned['first'])
    assert isinstance(saved_driver['breaks'], str)
    assert json.loads(saved_driver['breaks']) == breaks
    assert planned['active']()['drivers'][0]['breaks'] == saved_driver['breaks']


def test_empty_driver_time_patch_skips_matrix_and_updates_snapshot(client, planned, monkeypatch):
    matrix = Mock(side_effect=AssertionError('empty driver must not build a road matrix'))
    monkeypatch.setattr(settings, 'build_matrix', matrix)
    before = planned['active']()

    response = patch_driver(client, planned, planned['second'], shift_end=500, speed_kmh=25)
    assert response.is_success, response.text
    matrix.assert_not_called()
    after = planned['active']()
    assert after['id'] != before['id']
    second = after['drivers'][1]
    assert second['number_of_stops'] == 0
    assert second['shift_end'] == 500 and second['speed_kmh'] == 25
    assert after['metrics']['matrix_mode'] == 'retained'
    assert step_data(after['drivers'][0]) == step_data(before['drivers'][0])
    saved_driver = next(d for d in saved_snapshot(client, planned)['drivers'] if d['id'] == planned['second'])
    assert saved_driver['shift_end'] == 500 and saved_driver['speed_kmh'] == 25


def test_metadata_patch_creates_version_without_matrix(client, planned, monkeypatch):
    matrix = Mock(side_effect=AssertionError('metadata must not build a road matrix'))
    monkeypatch.setattr(settings, 'build_matrix', matrix)
    before = planned['active']()
    payload = {'name': 'Renamed', 'phone': '555-0100', 'plate': 'ABC123', 'types': 'van,cold'}

    response = patch_driver(client, planned, planned['first'], **payload)
    assert response.is_success, response.text
    matrix.assert_not_called()
    after = planned['active']()
    assert after['id'] != before['id']
    assert after['version_no'] == before['version_no'] + 1
    for key, value in payload.items():
        assert response.json()['item'][key] == value
        assert after['drivers'][0][key] == value
    saved_driver = next(d for d in saved_snapshot(client, planned)['drivers'] if d['id'] == planned['first'])
    assert {key: saved_driver[key] for key in payload} == payload


@pytest.mark.parametrize('payload', [
    {'capacity': -1}, {'capacity': None}, {'shift_start': -1}, {'shift_start': 1440},
    {'shift_end': None}, {'speed_kmh': 0}, {'speed_factor': 0},
    {'plate': 'x' * 81}, {'types': ['van']}, {'phone': 'x' * 101},
    {'breaks': [{'start': 600, 'end': 600}]},
    {'breaks': [{'start': 600, 'end': 610, 'duration_min': 11}]},
])
def test_driver_patch_validation(client, project, payload):
    response = client.post(
        f"/api/projects/{project['id']}/drivers",
        json={'name': 'D', 'shift_start': 540, 'shift_end': 1020, 'capacity': 10},
        headers={'If-Match': '0'},
    )
    assert response.is_success, response.text
    did = response.json()['item']['id']
    state = client.get(f"/api/projects/{project['id']}").json()
    response = client.patch(f'/api/drivers/{did}', json=payload,
                            headers={'If-Match': str(state['version'])})
    assert response.status_code == 422, response.text
    assert client.get(f"/api/projects/{project['id']}").json()['version'] == state['version']


def test_driver_patch_preserves_version_and_dispatch_locks(client, planned):
    stale = {'If-Match': str(planned['project_state']()['version'] - 1)}
    response = client.patch(f"/api/drivers/{planned['first']}", json={'capacity': 1}, headers=stale)
    assert response.status_code == 409
    assert response.json()['code'] == 'E_VERSION_CONFLICT'

    with client.app.state.sessions.begin() as db:
        db.get(Driver, planned['first']).dispatch_status = 'DISPATCHED'
    response = patch_driver(client, planned, planned['first'], capacity=1)
    assert response.status_code == 409
    assert response.json()['code'] == 'E_SETTINGS_CANNOT_BE_CHANGED'
