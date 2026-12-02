from io import BytesIO
from urllib.parse import unquote

import pytest
from openpyxl import load_workbook

from app.models import Driver


def create_project(client, name='装车表', plan_date='2026-11-17', city='montreal'):
    response = client.post('/api/projects', json={
        'name': name, 'plan_date': plan_date, 'city_code': city,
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


def test_loading_sheet_filters_city_and_date_and_exports_in_trip_order(client):
    first = create_project(client, '11.17蒙特利尔第一车近线')
    far = create_project(client, '11.17蒙特利尔远线')
    all_routes = create_project(client, '11.17全部蒙特利尔线')
    other_city = create_project(client, '渥太华', city='ottawa')
    other_day = create_project(client, '11.18蒙特利尔第一车', '2026-11-18')
    extra = create_project(client, '同城补单')
    for project, driver in ((first, '一车司机'), (far, '远线司机'), (all_routes, '全部司机'),
                            (other_city, '其他城市司机'), (other_day, '其他日期司机')):
        add_driver(client, project['id'], seq=1, name=driver)
    add_driver(client, first['id'], seq=2, name='占位司机', placeholder=1)

    base = f'/api/projects/{all_routes["id"]}/export/loading-sheet'
    candidates = client.get(base + '/projects').raise_for_status().json()
    assert (candidates['city'], candidates['date']) == ('蒙特利尔', '2026-11-17')
    assert unquote(client.get(base).raise_for_status().headers['content-disposition']).endswith(
        'Montreal装车顺序_2026-11-17.xlsx')
    assert [p['id'] for p in candidates['items']] == [first['id'], far['id'], all_routes['id'], extra['id']]
    assert [p['driver_count'] for p in candidates['items']] == [1, 1, 1, 0]
    rows = get_rows(client, all_routes['id'], f"{all_routes['id']},{far['id']},{first['id']}")
    assert [row[3] for row in rows[3:6]] == ['一车司机', '远线司机', '全部司机']
    assert client.get(base, params={'project_ids': str(other_city['id'])}).status_code == 422


def test_loading_sheet_limits_legacy_projects_without_a_city_to_single_export(client):
    first, second = [create_project(client, city=None) for _ in range(2)]
    base = f'/api/projects/{first["id"]}/export/loading-sheet'
    candidates = client.get(base + '/projects').raise_for_status().json()
    assert [p['id'] for p in candidates['items']] == [first['id']]
    assert client.get(base, params={'project_ids': str(second['id'])}).status_code == 422
    assert client.get(base).is_success


@pytest.mark.parametrize('project_ids', ['abc', '1,,2', '1,1', '0', '-1', '999999'])
def test_loading_sheet_rejects_duplicate_or_invalid_project_ids(client, project_ids):
    project = create_project(client)

    response = client.get(
        f'/api/projects/{project["id"]}/export/loading-sheet',
        params={'project_ids': project_ids},
    )

    assert response.status_code == 422, response.text
    assert response.json()['code'] == 'E_VALIDATION'
