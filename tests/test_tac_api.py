import json
import threading
import time

import pytest
from sqlalchemy import select

from app.models import Driver, Project, Solution, Step, TacEvent, TacRouteChoice, TacRun, Visit


def seed_tac_project(client):
    project = client.post('/api/projects', json={'name': '蒙特利尔 TAC 验证', 'plan_date': '2026-11-25'}).json()
    pid = project['id']
    with client.app.state.sessions() as db:
        db.add(Driver(id=1, project_id=pid, seq=1, name='MTL-Reda-2', person_key='reda', trip_seq=1,
                      capacity=20, shift_start=570, shift_end=900, start_address='Depot', start_lat=45.4,
                      start_lng=-73.5, end_address='Depot', end_lat=45.4, end_lng=-73.5, locked=0))
        for vid, lat, lng in [(1, 45.401, -73.518), (2, 45.406, -73.523), (3, 45.411, -73.528)]:
            db.add(Visit(id=vid, project_id=pid, name=f'V{vid}', address=f'{vid} Main', lat=lat, lng=lng,
                         tw_start=600, tw_end=720, duration_min=10, load=1))
        snapshot = {'project': {'id': pid, 'version': 0, 'depot_lat': 45.4, 'depot_lng': -73.5, 'settings': {}},
                    'drivers': [{'id': 1, 'name': 'MTL-Reda-2', 'capacity': 20, 'shift_start': 570, 'shift_end': 900,
                                 'start_lat': 45.4, 'start_lng': -73.5, 'end_lat': 45.4, 'end_lng': -73.5,
                                 'speed_kmh': None, 'speed_factor': None, 'breaks': [], 'locked': 0}],
                    'visits': [{'id': vid, 'name': f'V{vid}', 'address': f'{vid} Main', 'location_name': '',
                                'lat': lat, 'lng': lng, 'tw_start': 600, 'tw_end': 720, 'duration_min': 10, 'load': 1}
                               for vid, lat, lng in [(1, 45.401, -73.518), (2, 45.406, -73.523), (3, 45.411, -73.528)]]}
        db.add(Solution(id=1, project_id=pid, version_no=1, status='edited', metrics=json.dumps({'solver_version': 'test'}),
                        options=json.dumps({'_snapshot': snapshot}), unserved='[]', fingerprint='seed'))
        db.flush()
        db.add(Step(id=1, solution_id=1, driver_id=1, visit_id=None, stop_number=0, seq=0,
                    arrival_min=570, start_min=570, distance_m=0))
        for index, vid in enumerate([1, 2, 3], 1):
            db.add(Step(id=index + 1, solution_id=1, driver_id=1, visit_id=vid, stop_number=index,
                        seq=index, arrival_min=570 + index * 10, start_min=570 + index * 10,
                        finish_min=580 + index * 10, distance_m=1000, load=1))
        db.add(Step(id=5, solution_id=1, driver_id=1, visit_id=None, stop_number=999, seq=4,
                    arrival_min=630, start_min=630, distance_m=1000))
        row = db.get(Project, pid)
        row.active_solution_id = 1
        db.commit()
    return pid


def configure_fake_model(monkeypatch):
    import app.services.tac_runs as runs
    monkeypatch.setattr(runs, 'configuration', lambda: {
        'configured': True, 'provider': 'test', 'model_name': 'fake', 'config_id': 'test:fake',
        'base_url': '',
    })


def test_tac_status_reports_model_and_knowledge(client, monkeypatch, tmp_path):
    from app.services import model_provider
    monkeypatch.setattr(model_provider, 'TAC_MODEL_CONFIG_FILE', str(tmp_path / 'tac.json'))
    monkeypatch.setattr(model_provider, 'TAC_MODEL_NAME', '')
    pid = seed_tac_project(client)
    response = client.get(f'/api/projects/{pid}/tac/status')
    assert response.status_code == 200
    body = response.json()
    assert body['knowledge']['ready'] is True
    assert body['knowledge']['city'] == 'montreal'
    assert body['configured'] is False


def test_tac_read_only_run_persists_events_without_solution_write(client, monkeypatch):
    configure_fake_model(monkeypatch)
    pid = seed_tac_project(client)
    store = client.app.state.tac
    monkeypatch.setattr(store, 'decide_function', lambda instruction, analysis, knowledge: ({
        'action': 'analyze', 'reply': '已分析 Reda 的路线，未修改方案。', 'candidate_id': None,
    }, {}))
    before = client.get(f'/api/solutions/1').json()
    response = client.post(f'/api/projects/{pid}/tac/runs', json={'driver_id': 1, 'instruction': '看看这车哪里绕'},
                           headers={'Idempotency-Key': 'tac-test-1'})
    assert response.status_code == 202, response.text
    run_id = response.json()['run_id']
    for _ in range(100):
        snapshot = client.get(f'/api/projects/{pid}/tac/runs/{run_id}').json()
        if snapshot['run']['state'] in ('succeeded', 'failed', 'taken_over'):
            break
        time.sleep(.02)
    assert snapshot['run']['state'] == 'succeeded', snapshot['run']['error']
    assert [event['seq'] for event in snapshot['events']] == list(range(1, len(snapshot['events']) + 1))
    assert snapshot['events'][0]['phase'] == 'accepted'
    assert snapshot['events'][-1]['phase'] == 'completed'
    assert snapshot['run']['knowledge']['sha256']
    after = client.get(f'/api/solutions/1').json()
    assert after['id'] == before['id']
    assert after['project_version'] == before['project_version']
    assert [step['visit_id'] for step in after['drivers'][0]['steps']] == [step['visit_id'] for step in before['drivers'][0]['steps']]


def test_tac_events_use_dedicated_channel_and_sse_subscribes_to_it(client, monkeypatch):
    configure_fake_model(monkeypatch)
    pid = seed_tac_project(client)
    store = client.app.state.tac
    bus = client.app.state.events
    publications = []
    subscriptions = []
    original_publish = bus.publish
    original_subscribe = bus.subscribe

    def record_publish(channel, payload=None):
        publications.append(channel)
        return original_publish(channel, payload)

    def record_subscribe(channel):
        subscriptions.append(channel)
        return original_subscribe(channel)

    monkeypatch.setattr(bus, 'publish', record_publish)
    monkeypatch.setattr(bus, 'subscribe', record_subscribe)
    monkeypatch.setattr(store, 'decide_function', lambda *args: ({'action': 'analyze', 'reply': '完成'}, {}))
    response = client.post(f'/api/projects/{pid}/tac/runs', json={'driver_id': 1, 'instruction': '分析'})
    assert response.status_code == 202
    run_id = response.json()['run_id']
    for _ in range(100):
        snapshot = client.get(f'/api/projects/{pid}/tac/runs/{run_id}').json()
        if snapshot['run']['state'] in ('succeeded', 'failed'):
            break
        time.sleep(.02)
    assert snapshot['run']['state'] == 'succeeded', snapshot['run']['error']
    assert publications
    assert set(publications) == {f'tac:{pid}'}

    with client.stream('GET', f'/api/projects/{pid}/tac/runs/{run_id}/events') as stream:
        assert stream.status_code == 200
        for line in stream.iter_lines():
            if line == ': connected':
                break
    assert f'tac:{pid}' in subscriptions
    assert pid not in subscriptions


def test_tac_start_replays_same_idempotency_key(client, monkeypatch):
    configure_fake_model(monkeypatch)
    pid = seed_tac_project(client)
    store = client.app.state.tac
    monkeypatch.setattr(store, 'decide_function', lambda instruction, analysis, knowledge: ({
        'action': 'analyze', 'reply': '完成', 'candidate_id': None,
    }, {}))
    payload = {'driver_id': 1, 'instruction': '分析'}
    first = client.post(f'/api/projects/{pid}/tac/runs', json=payload, headers={'Idempotency-Key': 'tac-replay'})
    second = client.post(f'/api/projects/{pid}/tac/runs', json=payload, headers={'Idempotency-Key': 'tac-replay'})
    assert first.status_code == second.status_code == 202
    assert first.json()['run_id'] == second.json()['run_id']
    assert second.headers['Idempotent-Replay'] == 'true'


def test_tac_takeover_stops_queued_work(client, monkeypatch):
    configure_fake_model(monkeypatch)
    pid = seed_tac_project(client)
    store = client.app.state.tac
    monkeypatch.setattr(store, 'analysis_function', lambda *args: (_ for _ in ()).throw(AssertionError('must not analyze')))
    response = client.post(f'/api/projects/{pid}/tac/runs', json={'driver_id': 1, 'instruction': '顺一下'})
    assert response.status_code == 202
    run_id = response.json()['run_id']
    result = client.post(f'/api/projects/{pid}/tac/runs/{run_id}/takeover')
    assert result.status_code == 200
    assert result.json()['run']['state'] == 'taken_over'


@pytest.mark.parametrize('stage', ['analysis', 'decision'])
def test_tac_takeover_wins_analysis_race_without_duplicate_events(client, monkeypatch, stage):
    configure_fake_model(monkeypatch)
    pid = seed_tac_project(client)
    store = client.app.state.tac
    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    original_run = store._run

    def tracked_run(run_id):
        try:
            original_run(run_id)
        finally:
            finished.set()

    def wait_for_takeover():
        entered.set()
        assert release.wait(5), 'test did not release the TAC worker'

    def blocked_analysis(*args):
        wait_for_takeover()
        return fake_sequence_analysis(*args)

    def blocked_decision(*args):
        wait_for_takeover()
        return {'action': 'analyze', 'reply': '这个结果不应写入', 'candidate_id': None}, {}

    monkeypatch.setattr(store, '_run', tracked_run)
    monkeypatch.setattr(store, 'analysis_function', blocked_analysis if stage == 'analysis' else fake_sequence_analysis)
    monkeypatch.setattr(store, 'decide_function', blocked_decision if stage == 'decision' else
                        (lambda *args: ({'action': 'analyze', 'reply': '这个结果不应写入', 'candidate_id': None}, {})))
    response = client.post(f'/api/projects/{pid}/tac/runs', json={'driver_id': 1, 'instruction': '顺一下'})
    assert response.status_code == 202
    run_id = response.json()['run_id']
    try:
        assert entered.wait(5), f'TAC worker did not reach {stage}'
        path = f'/api/projects/{pid}/tac/runs/{run_id}/takeover'
        assert client.post(path).json()['run']['state'] == 'taken_over'
        # Repeated takeover requests are idempotent and must not append events.
        assert client.post(path).json()['run']['state'] == 'taken_over'
    finally:
        release.set()
    assert finished.wait(5), 'TAC worker did not exit after takeover'

    snapshot = client.get(f'/api/projects/{pid}/tac/runs/{run_id}').json()
    phases = [event['phase'] for event in snapshot['events']]
    assert snapshot['run']['state'] == 'taken_over'
    assert phases.count('taken_over') == 1
    assert 'completed' not in phases
    assert snapshot['result'] is None
    assert [message['role'] for message in snapshot['messages']] == ['user']
    with client.app.state.sessions() as db:
        assert db.get(TacRun, run_id).result_json == '{}'
        assert db.scalar(select(TacEvent.id).where(TacEvent.run_id == run_id, TacEvent.phase == 'completed')) is None


def fake_sequence_analysis(solution, driver_id, snapshot):
    baseline = {'candidate_id': 'current', 'order': [1, 2, 3], 'distance_km': 3.0, 'late_min': 0, 'late_count': 0,
                'overtime_min': 0, 'duration_min': 60, 'returned_min': 630, 'load': 3, 'capacity_ok': True,
                'group_violations': [], 'bank_transitions': 0, 'steps': []}
    candidate = {**baseline, 'candidate_id': 'c1', 'order': [3, 2, 1], 'distance_km': 2.0}
    return {'driver_id': driver_id, 'driver_name': 'MTL-Reda-2', 'solution_id': solution['id'],
            'project_version': solution['project_version'], 'baseline': baseline, 'candidates': [baseline, candidate],
            'best_candidate_id': 'c1', 'recommendation': 'review', 'auto_apply_allowed': False,
            'findings': [], 'detour_segments': [],
            'measurement': {'source': 'osrm', 'matrix_mode': 'osrm', 'degraded': None, 'fallback_cells': 0,
                            'geometry_status': None, 'geometry_crossings': None, 'road_km': None, 'river_boundary': ''},
            'rules': {'same_address_groups': [], 'proximity_groups': [], 'shift_end': 900, 'locked': False}}


def completed_sequence_run(client, monkeypatch, instruction='顺一下这车', analysis_function=fake_sequence_analysis):
    configure_fake_model(monkeypatch)
    pid = seed_tac_project(client)
    store = client.app.state.tac
    monkeypatch.setattr(store, 'analysis_function', analysis_function)
    monkeypatch.setattr(store, 'decide_function', lambda instruction, analysis, knowledge: ({
        'action': 'sequence', 'reply': '建议写回 c1。', 'candidate_id': 'c1',
    }, {}))
    response = client.post(f'/api/projects/{pid}/tac/runs', json={'driver_id': 1, 'instruction': instruction})
    assert response.status_code == 202
    run_id = response.json()['run_id']
    for _ in range(100):
        snapshot = client.get(f'/api/projects/{pid}/tac/runs/{run_id}').json()
        if snapshot['run']['state'] in ('succeeded', 'failed', 'taken_over'):
            break
        time.sleep(.02)
    assert snapshot['run']['state'] == 'succeeded', snapshot['run']['error']
    return pid, run_id


def test_tac_result_json_stores_decision_without_duplicate_analysis(client, monkeypatch):
    def bulky_analysis(*args):
        analysis = fake_sequence_analysis(*args)
        for candidate in [analysis['baseline'], *analysis['candidates']]:
            candidate['steps'] = [{'padding': 'x' * 2000} for _ in range(3)]
        return analysis

    pid, run_id = completed_sequence_run(client, monkeypatch, analysis_function=bulky_analysis)
    snapshot = client.get(f'/api/projects/{pid}/tac/runs/{run_id}').json()
    with client.app.state.sessions() as db:
        row = db.get(TacRun, run_id)
        result_json = row.result_json
        candidate_json = row.candidate_json
    result = json.loads(result_json)
    assert result == {'decision': {'action': 'sequence', 'reply': '建议写回 c1。', 'candidate_id': 'c1'}}
    assert 'analysis' not in result
    assert json.loads(candidate_json) == snapshot['analysis']
    assert snapshot['analysis'] is not None
    assert len(result_json.encode('utf-8')) < 1000
    assert len(candidate_json.encode('utf-8')) > 10_000
    assert (result_json + candidate_json).count('"driver_name"') == 1


def test_tac_apply_writes_candidate_and_replays_idempotently(client, monkeypatch):
    pid, run_id = completed_sequence_run(client, monkeypatch)
    version = client.get(f'/api/projects/{pid}').json()['version']
    payload = {'candidate_id': 'c1', 'if_match': version}
    first = client.post(f'/api/projects/{pid}/tac/runs/{run_id}/apply', json=payload,
                        headers={'Idempotency-Key': 'tac-apply-1'})
    assert first.status_code == 200, first.text
    body = first.json()
    assert body['changed'] is True
    assert [step['visit_id'] for step in body['solution']['drivers'][0]['steps'] if step['visit_id'] is not None] == [3, 2, 1]
    assert body['run']['result']['applied']['candidate_id'] == 'c1'
    assert 'analysis' not in body['run']['result']
    assert body['run']['analysis']['best_candidate_id'] == 'c1'
    assert body['run']['choice'] == {'kind': 'apply', 'candidate_id': 'c1', 'reason': None}
    assert any(event['phase'] == 'writing' for event in body['run']['events'])
    with client.app.state.sessions() as db:
        choice = db.get(TacRouteChoice, run_id)
        # The callback must retain the source solution even though move() replaced
        # it and expired the ORM objects loaded before the write transaction.
        assert json.loads(choice.payload_json)['solution_id'] == 1
    second = client.post(f'/api/projects/{pid}/tac/runs/{run_id}/apply', json=payload,
                         headers={'Idempotency-Key': 'tac-apply-1'})
    assert second.status_code == 200
    assert second.headers['Idempotent-Replay'] == 'true'
    assert second.json()['solution']['id'] == body['solution']['id']


def test_tac_apply_rejects_stale_version_and_unknown_candidate(client, monkeypatch):
    pid, run_id = completed_sequence_run(client, monkeypatch)
    stale = client.post(f'/api/projects/{pid}/tac/runs/{run_id}/apply', json={'candidate_id': 'c1', 'if_match': 999})
    assert stale.status_code == 409
    assert stale.json()['code'] == 'E_VERSION_CONFLICT'
    version = client.get(f'/api/projects/{pid}').json()['version']
    unknown = client.post(f'/api/projects/{pid}/tac/runs/{run_id}/apply', json={'candidate_id': 'made-up', 'if_match': version})
    assert unknown.status_code == 422


def test_tac_apply_rejects_degraded_measurement(client, monkeypatch):
    def degraded(*args):
        analysis = fake_sequence_analysis(*args)
        analysis['measurement']['fallback_cells'] = 1
        return analysis

    pid, run_id = completed_sequence_run(client, monkeypatch, analysis_function=degraded)
    version = client.get(f'/api/projects/{pid}').json()['version']
    response = client.post(f'/api/projects/{pid}/tac/runs/{run_id}/apply',
                           json={'candidate_id': 'c1', 'if_match': version})
    assert response.status_code == 422
    assert response.json()['code'] == 'E_TAC_RULE_VIOLATION'
    assert client.get(f'/api/projects/{pid}').json()['version'] == version


def test_tac_keep_records_reason_without_changing_plan_and_guides_next_run(client, monkeypatch):
    def measurable(*args):
        analysis = fake_sequence_analysis(*args)
        baseline, candidate = analysis['candidates']
        baseline['timing'] = {'wait_min': 0}
        candidate.update(duration_min=90, timing={'wait_min': 31})
        analysis['objective_candidates'] = {'distance': 'c1', 'time': 'current', 'smooth': 'current'}
        return analysis

    pid, run_id = completed_sequence_run(client, monkeypatch, analysis_function=measurable)
    version = client.get(f'/api/projects/{pid}').json()['version']
    path = f'/api/projects/{pid}/tac/runs/{run_id}'
    request = {'if_match': version, 'reason': 'avoid_wait'}
    keep = client.post(f'{path}/keep', json=request)
    assert keep.status_code == 200, keep.text
    assert keep.json()['choice'] == {'kind': 'keep', 'candidate_id': 'current', 'reason': 'avoid_wait'}
    assert client.post(f'{path}/keep', json=request).json()['choice'] == keep.json()['choice']
    assert client.get(f'/api/projects/{pid}').json()['version'] == version
    assert client.post(f'{path}/apply', json={**request, 'candidate_id': 'c1'}).status_code == 409

    started = client.post(f'/api/projects/{pid}/tac/runs', json={'driver_id': 1, 'instruction': '分析相似路线'})
    assert started.status_code == 202, started.text
    next_run = started.json()['run_id']
    for _ in range(100):
        snapshot = client.get(f'/api/projects/{pid}/tac/runs/{next_run}').json()
        if snapshot['run']['state'] == 'succeeded':
            break
        time.sleep(.02)
    assert snapshot['analysis']['preference']['candidate_id'] == 'current'
    assert snapshot['analysis']['preference']['reason'] == 'avoid_wait'
    assert snapshot['choice'] is None
