import io
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.main import create_app

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")) as client:
        yield client


@pytest.fixture
def project(client):
    response = client.post('/api/projects', json={'name': '阶段1验证', 'plan_date': '2026-11-17'})
    assert response.status_code == 201, response.text
    return response.json()


def preview(client, project, filename, content, kind='visits', mapping=None):
    import json
    data = {'kind': kind}
    if mapping is not None:
        data['mapping'] = json.dumps(mapping)
    response = client.post(f"/api/projects/{project['id']}/imports/preview", data=data,
                           files={'file': (filename, content)})
    assert response.status_code == 202, response.text
    key = response.json()['import_id']
    for _ in range(200):
        report = client.get(f"/api/projects/{project['id']}/imports/{key}").json()
        if report['state'] in ('ready', 'failed'):
            assert report['state'] == 'ready', report
            return report
        time.sleep(.01)
    raise AssertionError('import preview timed out')


def commit(client, project, report, version=0):
    return client.post(f"/api/projects/{project['id']}/imports/commit",
                       json={'import_id': report['import_id']}, headers={'If-Match': str(version)})


def xlsx(rows):
    book = Workbook()
    for row in rows:
        book.active.append(row)
    output = io.BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()
