import io
import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

# Keep deterministic tests independent of a developer's local OSRM container.
os.environ.setdefault("CHRISDISPATCH_OSRM_URL", "")

from app.main import create_app

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")) as client:
        yield client


@pytest.fixture
def project(client):
    response = client.post('/api/projects', json={'name': '阶段1验证', 'plan_date': '2026-11-17',
                                                  'depot_lat': 45.40021, 'depot_lng': -73.51757})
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


@pytest.fixture
def small_snapshot():
    return {'project':{'id':1,'version':0,'depot_lat':45.40021,'depot_lng':-73.51757},
            'drivers':[{'id':i+1,'seq':i+1,'name':f'D{i+1}','person_key':f'P{i+1}','trip_seq':1,
                        'plate':None,'phone':None,'capacity':20,'start_lat':None,'start_lng':None,
                        'shift_start':690,'shift_end':1020,'start_address':'depot'} for i in range(3)],
            'visits':[{'id':i+1,'name':f'V{i+1}','lat':45.401+i*.0005,'lng':-73.518-i*.0003,
                       'duration_min':5,'load':2,'tw_start':690,'tw_end':990,'address':'address',
                       'notes':None,'notes2':None,'types':None,'custom_notes':{}} for i in range(20)]}
