import csv
import io
from time import perf_counter

from app import engine_versions
from app.services.route_optimization import LocalRoutes

from conftest import commit, preview, xlsx
from test_jobs import load_small


def active(client, project):
    info = client.get(f"/api/projects/{project['id']}").json()
    return client.get(f"/api/solutions/{info['current_solution']}").json()


def action(client, plan, op, body, expect=200):
    response = client.request('PATCH' if op == 'steps' else 'POST', f"/api/solutions/{plan['id']}/{op}",
                              headers={'If-Match': str(plan['project_version'])}, json=body)
    assert response.status_code == expect, response.text
    return response.json()


def visits(driver):
    return [s['visit_id'] for s in driver['steps'] if s['visit_id'] is not None]


def route(driver):
    return [{k: v for k, v in s.items() if k not in ('id', 'solution_id')} for s in driver['steps']]


def test_draft_empty_depots_and_visits_first(client, project):
    content = xlsx([['Name', 'Address', 'Latitude', 'Longitude', 'Duration', 'Load'], ['A', 'address', 45.4, -73.5, 3, 2]])
    assert commit(client, project, preview(client, project, 'visits.xlsx', content), 0).is_success
    draft = active(client, project)
    assert draft['status'] == 'draft' and not draft['drivers'] and not draft['can_revert']
    assert [u['reason'] for u in draft['unserved']] == ['not_assigned']
    source = xlsx([['Driver Name','Start Address','Shift Start','Shift End','Capacity'], ['D','depot','11:30','17:00',20]])
    assert commit(client, project, preview(client, project, 'drivers.xlsx', source, 'drivers'), 1).is_success
    hydrated = active(client, project)
    assert hydrated['id'] == draft['id'] and hydrated['status'] == 'draft'
    assert hydrated['version_no'] == 1 and not hydrated['can_undo']
    assert [hydrated['metrics'][key] for key in ('vehicles_used','unserved','total_distance_km','total_time_min')] == [0]*4
    assert [s['stop_number'] for s in hydrated['drivers'][0]['steps']] == [0,999]
    assert action(client, hydrated, 'optimize-routes', {'driver_ids':[hydrated['drivers'][0]['id']]}) == hydrated
    file = client.get(f"/api/projects/{project['id']}/export/solution")
    assert file.is_success and not file.content.startswith(b'\xef\xbb\xbf') and b'\r\n' in file.content
    assert [len(row) for row in csv.reader(io.StringIO(file.text))] == [31]*3


def test_batch_sort_and_append_preserve_other_routes(client, project, small_snapshot):
    load_small(client, project, small_snapshot)
    draft = active(client, project)
    one, two, other = [d['id'] for d in draft['drivers']]
    ids = [u['visit_id'] for u in draft['unserved']]
    assigned = action(client, draft, 'steps', {'moves':[{'visit_id':v,'driver_id':one} for v in ids[:9][::-1]], 'optimize':True})
    assert assigned['version_no'] == 2 and set(visits(assigned['drivers'][0])) == set(ids[:9])
    assert [route(d) for d in assigned['drivers'][1:]] == [route(d) for d in draft['drivers'][1:]]
    action(client, draft, 'optimize-routes', {'driver_ids':[one]}, 409)
    action(client, assigned, 'optimize-routes', {'driver_ids':[99999]}, 422)
    assert '至少选择一辆车' in action(client, assigned, 'assign-and-optimize', {'driver_ids':[], 'visit_ids':[ids[9]]}, 422)['message']
    ordered = action(client, assigned, 'optimize-routes', {'driver_ids':[one]})
    assert set(visits(ordered['drivers'][0])) == set(ids[:9])
    assert ordered['drivers'][0]['steps'][0]['arrival_min'] == assigned['drivers'][0]['steps'][0]['arrival_min']
    assert visits(action(client, ordered, 'optimize-routes', {'driver_ids':[one]})['drivers'][0]) == visits(ordered['drivers'][0])
    ordered = active(client, project)
    payload = {'driver_ids':[two], 'visit_ids':[ids[0],ids[9]]}
    action(client, ordered, 'assign-and-optimize', payload, 422)
    edited = action(client, ordered, 'assign-and-optimize', {**payload,'driver_ids':[one,two]})
    assert route(edited['drivers'][2]) == route(ordered['drivers'][2])
    assert set(visits(edited['drivers'][0])+visits(edited['drivers'][1])) == set(ids[:10])
    content = xlsx([['Name', 'Address', 'Latitude', 'Longitude', 'Duration', 'Load'], ['appended', 'address', 45.4, -73.5, 3, 2]])
    assert commit(client, project, preview(client, project, 'extra.xlsx', content), edited['project_version']).is_success
    appended = active(client, project)
    assert [route(d) for d in appended['drivers']] == [route(d) for d in edited['drivers']]
    assert {u['visit']['name'] for u in appended['unserved']} - {u['visit']['name'] for u in edited['unserved']} == {'appended'}
    assert client.get(f"/api/solutions/{draft['id']}").json()['status'] == 'draft'


def test_local_sort_30_points_reports_soft_lateness(client, project, small_snapshot):
    template = small_snapshot['visits'][0]
    small_snapshot['visits'] = [dict(template, id=i+1, name=f'V{i+1}', lat=45.40 + i*.0002, lng=-73.51-i*.0001) for i in range(30)]
    load_small(client, project, small_snapshot)
    draft = active(client, project)
    did = draft['drivers'][0]['id']
    ids = [u['visit_id'] for u in draft['unserved']]
    response = client.patch(f'/api/visits/{ids[-1]}', json={'tw_start':600,'tw_end':620}, headers={'If-Match':str(draft['project_version'])})
    assert response.is_success, response.text
    initial = action(client, active(client,project), 'steps', {'moves':[{'visit_id':v,'driver_id':did} for v in reversed(ids)]})
    tick = perf_counter()
    sorted_plan = action(client, initial, 'optimize-routes', {'driver_ids':[did]})
    print(f'30-stop optimize-routes: {(perf_counter()-tick)*1000:.1f}ms')
    assert set(visits(sorted_plan['drivers'][0])) == set(ids)
    assert any(w['code']=='LATE' and w['visit_id']==ids[-1] for w in sorted_plan['warnings'])
    assert any(w['code']=='OVER_CAPACITY' and w['driver_id']==did for w in sorted_plan['warnings'])


def test_engine_switch_reports_running_version_and_preserves_saved_version(client, project, small_snapshot, monkeypatch):
    load_small(client, project, small_snapshot)
    draft = active(client, project)
    did = draft['drivers'][0]['id']
    moves = [{'visit_id': row['visit_id'], 'driver_id': did} for row in draft['unserved'][:4]]

    monkeypatch.setattr(engine_versions, 'LOCAL_ENGINE_VERSION', engine_versions.DEFAULT_LOCAL_ENGINE_VERSION)
    assert client.get('/api/engines').json()['local']['version'] == 'v1.0'
    optimized = action(client, draft, 'steps', {'moves': moves, 'optimize': True})
    assert optimized['metrics']['local_engine'] == {
        'name': 'ChrisDispatchEngine', 'version': 'v1.0', 'driver_ids': [did],
    }

    monkeypatch.setattr(engine_versions, 'LOCAL_ENGINE_VERSION', engine_versions.LEGACY_LOCAL_ENGINE_VERSION)
    assert client.get('/api/engines').json()['local']['version'] == 'legacy'
    saved = client.get(f"/api/solutions/{optimized['id']}").json()
    assert saved['metrics']['local_engine'] == optimized['metrics']['local_engine']
    assert visits(saved['drivers'][0]) == visits(optimized['drivers'][0])

    def unexpected_ranked_search(*args, **kwargs):
        raise AssertionError('legacy must skip ranked search')

    monkeypatch.setattr(LocalRoutes, 'ranked_search', unexpected_ranked_search)
    fallback = action(client, saved, 'optimize-routes', {'driver_ids': [did]})
    assert fallback['metrics']['local_engine']['version'] == 'legacy'
    assert set(visits(fallback['drivers'][0])) == set(visits(saved['drivers'][0]))
