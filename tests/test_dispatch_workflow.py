import pytest
from test_solution_moves import seed, patch, navigation


def test_swap_same_depots_preserves_distance_and_orders(client, project):
    before = seed(client, project, 18)
    a, b = before['drivers'][:2]
    response = client.post(f"/api/solutions/{before['id']}/swap-route", json={'driver_a':a['id'], 'driver_b':b['id']}, headers={'If-Match':str(before['project_version'])})
    assert response.status_code == 200, response.text
    after = response.json()
    aa, bb = after['drivers'][:2]
    assert [s['visit_id'] for s in a['steps']] == [s['visit_id'] for s in bb['steps']]
    assert [s['visit_id'] for s in b['steps']] == [s['visit_id'] for s in aa['steps']]
    old_km = sum(s['distance_m'] for d in (a,b) for s in d['steps'])/1000
    new_km = sum(s['distance_m'] for d in (aa,bb) for s in d['steps'])/1000
    assert new_km == pytest.approx(old_km)
    print(f'swap_pair_km: {old_km} -> {new_km}')
    assert after['version_no'] == before['version_no']+1
    assert navigation(client, after, 'undo').status_code == 200


def test_dispatch_persists_timestamp_and_settings_readonly(client, project):
    s = seed(client, project)
    did = s['drivers'][0]['id']
    r = client.patch(f'/api/drivers/{did}/dispatch',json={'status':'DISPATCHED'},headers={'If-Match':str(s['project_version'])})
    assert r.status_code == 200,r.text
    state = client.get(f"/api/projects/{project['id']}/dispatch").json()
    assert state['items'][0]['status'] == 'DISPATCHED'
    assert state['items'][0]['updated_at']
    assert client.get(f"/api/projects/{project['id']}").json()['read_only']
    blocked = client.patch(f"/api/projects/{project['id']}/settings",json={'road_factor':1.4},headers={'If-Match':str(state['version'])})
    assert blocked.status_code == 409
    assert blocked.json()['code'] == 'E_SETTINGS_CANNOT_BE_CHANGED'
    restored = client.patch(f'/api/drivers/{did}/dispatch',json={'status':'WAITING_FOR_DISPATCH'},headers={'If-Match':str(state['version'])})
    assert restored.status_code == 200


def test_force_schedules_or_reports_constraints(client, project):
    s = seed(client, project)
    vid = s['drivers'][0]['steps'][1]['visit_id']
    s = patch(client,s,[{'visit_id':vid,'driver_id':None}]).json()
    response = client.post(f"/api/solutions/{s['id']}/force-schedule-all",headers={'If-Match':str(s['project_version'])})
    assert response.status_code == 200,response.text
    after = response.json()
    assert after['unserved'] == []
    assert sum(d['number_of_stops'] for d in after['drivers']) == 8
    assert after['version_no'] == s['version_no']+1
