from contextlib import contextmanager
from copy import deepcopy
from unittest.mock import Mock

import pytest

from test_solution_moves import seed, patch, navigation
from app.services import manual_plan, matrix, osrm_endpoint, solution_edits, visits as visits_service
from app.services.projects import claim_version, get_project

def test_nine_stops_one_atomic_version(client, project):
    original = seed(client, project, 150)
    ids = [s['visit_id'] for d in original['drivers'] for s in d['steps'] if s['visit_id'] is not None][:9]
    response = patch(client, original, [{'visit_id':vid, 'driver_id':original['drivers'][-1]['id'], 'position':None} for vid in ids])
    assert response.status_code == 200
    result = response.json()
    assert result['version_no'] == original['version_no'] + 1
    assert len(client.get(f"/api/projects/{project['id']}/solutions").json()['items']) == 2
    assert [s['visit_id'] for s in result['drivers'][-1]['steps'] if s['visit_id'] in ids] == ids
    assert navigation(client, result, 'undo').json()['id'] == original['id']

def test_delete_hard_removes_visit_and_affected_history(client, project):
    original = seed(client, project)
    vid = original['drivers'][0]['steps'][1]['visit_id']
    response = client.delete(f'/api/visits/{vid}', headers={'If-Match':str(original['project_version'])})
    assert response.status_code == 200
    assert response.json()['deleted'] == 1
    current = client.get(f"/api/projects/{project['id']}").json()
    assert response.json()['solution_id'] == current['current_solution']
    assert current['visit_count'] == 7
    result = client.get(f"/api/solutions/{current['current_solution']}").json()
    assert all(s['visit_id'] != vid for d in result['drivers'] for s in d['steps'])
    assert navigation(client, result, 'undo').json()['code'] == 'E_NO_UNDO'
    assert client.get(f"/api/solutions/{original['id']}").status_code == 404
    from sqlalchemy import select
    from app.models import Solution, Step, Visit
    with client.app.state.sessions() as db:
        assert db.get(Visit, vid) is None
        assert db.get(Solution, original['id']) is None
        assert db.scalar(select(Step.id).where(Step.visit_id == vid)) is None


def test_bulk_delete_visits_and_retain_unaffected_routes(client, project):
    original = seed(client, project)
    ids = [original['drivers'][0]['steps'][1]['visit_id'],
           original['drivers'][1]['steps'][1]['visit_id']]
    unaffected = original['drivers'][2]
    response = client.post(f"/api/projects/{project['id']}/visits/bulk-delete",
                           json={'visit_ids': ids}, headers={'If-Match': str(original['project_version'])})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['deleted'] == 2
    assert result['version'] == original['project_version'] + 1
    current = client.get(f"/api/projects/{project['id']}").json()
    assert current['visit_count'] == 6
    assert result['solution_id'] == current['current_solution']
    saved = client.get(f"/api/solutions/{result['solution_id']}").json()
    saved_by_id = {d['id']: d for d in saved['drivers']}
    saved_unaffected = saved_by_id[unaffected['id']]
    assert {k: v for k, v in saved_unaffected.items() if k != 'steps'} == {k: v for k, v in unaffected.items() if k != 'steps'}
    route_fields = ('visit_id', 'stop_number', 'seq', 'arrival_min', 'start_min', 'finish_min',
                    'idle_min', 'distance_m', 'load', 'duration_min', 'distance_km')
    assert [{k: step[k] for k in route_fields} for step in saved_unaffected['steps']] == [
        {k: step[k] for k in route_fields} for step in unaffected['steps']]
    remaining = [s['visit_id'] for d in saved['drivers'] for s in d['steps'] if s['visit_id'] is not None]
    assert len(remaining) == 6 and not set(ids).intersection(remaining)


def test_bulk_delete_empty_array_is_validation_error(client, project):
    original = seed(client, project)
    response = client.post(f"/api/projects/{project['id']}/visits/bulk-delete",
                           json={'visit_ids': []}, headers={'If-Match': str(original['project_version'])})
    assert response.status_code == 422
    assert response.json()['code'] == 'E_VALIDATION'
    assert client.get(f"/api/solutions/{original['id']}").json() == original


def test_bulk_delete_foreign_project_visit_is_not_found(client, project):
    original = seed(client, project)
    depot = {key: project[key] for key in ('depot_lat', 'depot_lng')}
    other_project = client.post('/api/projects', json={'name': '其他项目', 'plan_date': '2026-11-17', **depot}).json()
    other = seed(client, other_project)
    foreign_id = original['drivers'][0]['steps'][1]['visit_id']
    response = client.post(f"/api/projects/{other_project['id']}/visits/bulk-delete",
                           json={'visit_ids': [foreign_id]},
                           headers={'If-Match': str(other['project_version'])})
    assert response.status_code == 404
    assert response.json()['code'] == 'E_NOT_FOUND'
    assert client.get(f"/api/solutions/{original['id']}").json() == original
    assert client.get(f"/api/solutions/{other['id']}").json() == other


def test_bulk_delete_stale_if_match_conflicts_before_prewarm(client, project, monkeypatch):
    original = seed(client, project)
    matrix_mock = Mock()
    monkeypatch.setattr(visits_service, 'build_matrix', matrix_mock)
    response = client.post(f"/api/projects/{project['id']}/visits/bulk-delete",
                           json={'visit_ids': [original['drivers'][0]['steps'][1]['visit_id']]},
                           headers={'If-Match': str(original['project_version'] - 1)})
    assert response.status_code == 409
    assert response.json()['code'] == 'E_VERSION_CONFLICT'
    matrix_mock.assert_not_called()
    assert client.get(f"/api/solutions/{original['id']}").json() == original


@pytest.mark.parametrize('operation', ['patch', 'delete'])
def test_visit_edits_prewarm_changed_matrix_before_write_lock(client, project, monkeypatch, operation):
    original = seed(client, project)
    source = original['drivers'][0]
    vid = source['steps'][1]['visit_id']
    real_transaction = solution_edits.transaction
    real_build = matrix.build_matrix
    real_recompute = manual_plan.recompute
    events = []
    built = []

    @contextmanager
    def tracked_transaction(db):
        events.append(('transaction', None))
        with real_transaction(db):
            yield

    def build(snapshot):
        events.append(('matrix', deepcopy(snapshot)))
        result = real_build(snapshot)
        built.append(result)
        return result

    matrix_mock = Mock(side_effect=build)
    recompute_mock = Mock(wraps=real_recompute)
    monkeypatch.setattr(solution_edits, 'transaction', tracked_transaction)
    monkeypatch.setattr(visits_service, 'build_matrix', matrix_mock)
    monkeypatch.setattr(manual_plan, 'build_matrix', matrix_mock)
    monkeypatch.setattr(manual_plan, 'recompute', recompute_mock)
    monkeypatch.setattr(matrix, 'OSRM_URL', '')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', '')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})

    if operation == 'patch':
        response = client.patch(f'/api/visits/{vid}', json={'lat': 45.49, 'lng': -73.49},
                                headers={'If-Match': str(original['project_version'])})
    else:
        response = client.post(f"/api/projects/{project['id']}/visits/bulk-delete",
                               json={'visit_ids': [vid]},
                               headers={'If-Match': str(original['project_version'])})
    assert response.status_code == 200, response.text
    assert [kind for kind, _ in events] == ['matrix', 'transaction']
    assert matrix_mock.call_count == 1
    assert len(built) == 1 and built[0]['degraded']
    assert recompute_mock.call_args.kwargs['matrix'] is built[0]

    warm_snapshot = events[0][1]
    warm_visit = next(v for v in warm_snapshot['visits'] if v['id'] == vid) if operation == 'patch' else None
    if operation == 'patch':
        assert warm_visit['lat'] == 45.49 and warm_visit['lng'] == -73.49
    else:
        assert all(v['id'] != vid for v in warm_snapshot['visits'])
    retained = recompute_mock.call_args.kwargs['retained']
    assert source['id'] not in retained
    assert original['drivers'][1]['id'] in retained


@pytest.mark.parametrize('operation', ['patch', 'delete'])
def test_visit_edits_recheck_version_after_prewarm(client, project, monkeypatch, operation):
    original = seed(client, project)
    vid = original['drivers'][0]['steps'][1]['visit_id']
    real_build = matrix.build_matrix
    matrix_mock = Mock(side_effect=real_build)
    recompute_mock = Mock(wraps=manual_plan.recompute)

    def compete(snapshot):
        with client.app.state.sessions() as db:
            claim_version(db, project['id'], str(original['project_version']))
            get_project(db, project['id']).name = '并发修改'
            db.commit()
        return real_build(snapshot)

    matrix_mock.side_effect = compete
    monkeypatch.setattr(visits_service, 'build_matrix', matrix_mock)
    monkeypatch.setattr(manual_plan, 'recompute', recompute_mock)
    monkeypatch.setattr(matrix, 'OSRM_URL', '')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URL', '')
    monkeypatch.setattr(osrm_endpoint, 'OSRM_URLS', {})
    if operation == 'patch':
        response = client.patch(f'/api/visits/{vid}', json={'load': 9},
                                headers={'If-Match': str(original['project_version'])})
    else:
        response = client.post(f"/api/projects/{project['id']}/visits/bulk-delete",
                               json={'visit_ids': [vid]},
                               headers={'If-Match': str(original['project_version'])})
    assert response.status_code == 409
    assert response.json()['code'] == 'E_VERSION_CONFLICT'
    assert matrix_mock.call_count == 1
    recompute_mock.assert_not_called()
    current = client.get(f"/api/projects/{project['id']}").json()
    assert current['name'] == '并发修改'
    assert current['version'] == original['project_version'] + 1
    assert current['visit_count'] == 8
    assert current['current_solution'] == original['id']
