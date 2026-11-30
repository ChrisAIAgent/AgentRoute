from io import BytesIO

import pytest
from openpyxl import load_workbook

from app.models import Driver


def create_project(client, name='装车表', plan_date='2026-11-17'):
    response = client.post('/api/projects', json={
        'name': name, 'plan_date': plan_date,
        'depot_lat': 45.40021, 'depot_lng': -73.51757,
    })
    assert response.status_code == 201, response.text
    return response.json()


def add_driver(client, project_id, *, seq, name, plate=None, placeholder=0):
    with client.app.state.sessions() as db:
        db.add(Driver(
            project_id=project_id, seq=seq, name=name, plate=plate, person_key=f'{project_id}-{seq}',
            capacity=20, shift_start=690, shift_end=1020, start_address='depot',
            is_placeholder=placeholder,
        ))
        db.commit()


def get_rows(client, project_id, project_ids):
    response = client.get(
        f'/api/projects/{project_id}/export/loading-sheet',
        params={'project_ids': project_ids},
    )
    assert response.status_code == 200, response.text
    assert response.headers['content-type'] == 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    workbook = load_workbook(BytesIO(response.content), data_only=True)
    sheet = workbook.active
    rows = list(sheet.iter_rows(min_row=1, max_col=5, values_only=True))
    workbook.close()
    return rows


def test_loading_sheet_merges_projects_in_selected_order_and_skips_placeholders(client):
    first = create_project(client, '第一项目')
    second = create_project(client, '第二项目')
    add_driver(client, first['id'], seq=2, name='第一项目二号', plate='SECOND')
    add_driver(client, first['id'], seq=1, name='占位司机', plate='HIDDEN', placeholder=1)
    add_driver(client, first['id'], seq=1, name='第一项目一号', plate='FIRST')
    add_driver(client, second['id'], seq=1, name='第二项目一号')

    rows = get_rows(client, first['id'], f"{second['id']},{first['id']}")

    assert rows[1] == ('出车时间', '顺序', '车牌号', '司机名', '车型')
    assert rows[2] == (None, None, None, None, None), '模板第 3 行必须保持空行'
    assert rows[3:7] == [
        (None, 1, None, '第二项目一号', None),
        (None, 2, 'FIRST', '第一项目一号', None),
        (None, 3, 'SECOND', '第一项目二号', None),
        (None, 4, None, None, None),
    ]


def test_loading_sheet_rejects_projects_on_different_dates(client):
    first = create_project(client)
    second = create_project(client, '另一天', '2026-11-18')

    response = client.get(
        f'/api/projects/{first["id"]}/export/loading-sheet',
        params={'project_ids': f'{first["id"]},{second["id"]}'},
    )

    assert response.status_code == 422
    assert response.json()['code'] == 'E_VALIDATION'


@pytest.mark.parametrize('project_ids', ['abc', '1,,2', '1,1', '0', '-1', '999999'])
def test_loading_sheet_rejects_duplicate_or_invalid_project_ids(client, project_ids):
    project = create_project(client)

    response = client.get(
        f'/api/projects/{project["id"]}/export/loading-sheet',
        params={'project_ids': project_ids},
    )

    assert response.status_code == 422, response.text
    assert response.json()['code'] == 'E_VALIDATION'
