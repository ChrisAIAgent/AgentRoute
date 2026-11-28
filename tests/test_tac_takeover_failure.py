import threading

from tests.test_tac_api import configure_fake_model, seed_tac_project


def test_takeover_wins_late_model_failure(client, monkeypatch):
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

    def failing_decision(*args):
        entered.set()
        assert release.wait(5), 'test did not release the TAC worker'
        raise RuntimeError('late model failure')

    monkeypatch.setattr(store, '_run', tracked_run)
    monkeypatch.setattr(store, 'decide_function', failing_decision)
    response = client.post(f'/api/projects/{pid}/tac/runs', json={'driver_id': 1, 'instruction': '顺一下'})
    assert response.status_code == 202
    run_id = response.json()['run_id']
    try:
        assert entered.wait(5), 'TAC worker did not reach the model call'
        takeover = client.post(f'/api/projects/{pid}/tac/runs/{run_id}/takeover')
        assert takeover.json()['run']['state'] == 'taken_over'
    finally:
        release.set()
    assert finished.wait(5), 'TAC worker did not exit after the model failure'

    snapshot = client.get(f'/api/projects/{pid}/tac/runs/{run_id}').json()
    phases = [event['phase'] for event in snapshot['events']]
    assert snapshot['run']['state'] == 'taken_over'
    assert phases.count('taken_over') == 1
    assert 'failed' not in phases
    assert snapshot['result'] is None
    assert [message['role'] for message in snapshot['messages']] == ['user']
