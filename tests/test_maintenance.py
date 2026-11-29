from contextlib import closing
from io import BytesIO
import json
import sqlite3
from zipfile import ZipFile

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.services.maintenance import Maintenance, log
from test_jobs import load_small, wait_job


def test_snapshot_before_solve_restore_and_retention(tmp_path, small_snapshot):
    path = tmp_path / 'app.db'
    url = f'sqlite:///{path.as_posix()}'
    maintenance = Maintenance(path)
    with TestClient(create_app(url)) as client:
        depot = {key: small_snapshot['project'][key] for key in ('depot_lat', 'depot_lng')}
        project = client.post('/api/projects', json={'name': 'Before solve', 'plan_date': '2026-11-17', **depot}).json()
        load_small(client, project, small_snapshot)
        for _ in range(10):
            maintenance.snapshot()
        job = client.post(f"/api/projects/{project['id']}/solve", json={'options': {'time_limit_s': 2}})
        assert job.status_code == 202, job.text
        assert wait_job(client, job.json()['job_id']).json()['state'] == 'succeeded'
        name = maintenance.snapshots()[0].name
        assert len(maintenance.snapshots()) == 10
        with closing(sqlite3.connect(maintenance.snapshots()[0])) as db:
            assert db.execute('SELECT count(*) FROM visit').fetchone()[0] == 20
            assert db.execute('SELECT count(*) FROM job').fetchone()[0] == 0
        with pytest.raises(RuntimeError):
            maintenance.restore(name)

    rescue = maintenance.restore(name)
    with closing(sqlite3.connect(rescue)) as db:
        assert db.execute('SELECT count(*) FROM job').fetchone()[0] == 1
    with TestClient(create_app(url)) as client:
        assert client.get(f"/api/jobs/{job.json()['job_id']}").status_code == 404
        assert client.get(f"/api/projects/{project['id']}").json()['visit_count'] == 20


def test_diagnostic_tail_has_versions_and_no_database(client):
    for i in range(205):
        log.info('diagnostic line %03d', i)
    response = client.get('/api/maintenance/diagnostics')
    assert response.status_code == 200
    with ZipFile(BytesIO(response.content)) as archive:
        assert set(archive.namelist()) == {'versions.json', 'app.log'}
        lines = archive.read('app.log').decode().splitlines()
        assert len(lines) == 200 and lines[0].endswith('line 005') and lines[-1].endswith('line 204')
        assert json.loads(archive.read('versions.json'))['ortools'] == '9.15.6755'
