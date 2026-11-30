from pathlib import Path

import pytest

from app.services import road_health


def test_health(client):
    assert client.get('/api/health').json() == {'status': 'ok', 'solver': 'ortools', 'solver_version':'9.15.6755'}
    response = client.get('/api/missing')
    assert response.status_code == 404
    assert response.json()['code'] == 'E_NOT_FOUND'


def _configure_road_probe(monkeypatch):
    monkeypatch.setattr(road_health, 'OSRM_URL', 'http://osrm')
    monkeypatch.setattr(road_health, 'OSRM_PROBE', '2.35,48.85;2.41,48.87')
    monkeypatch.setattr(road_health, 'OSRM_DATASET', 'test-region.osrm')
    monkeypatch.setattr(road_health, 'OSRM_DATA_VERSION', 'test-release')


def _road_data():
    return {'code': 'Ok', 'sources': [{'distance': 18}, {'distance': 18}],
            'destinations': [{'distance': 18}, {'distance': 18}],
            'durations': [[0, 360], [380, 0]], 'distances': [[0, 4600], [4500, 0]]}


@pytest.mark.parametrize('snap_distance, reverse_duration, expected, reason', [
    (18, 380, 200, None), (6_000, 380, 503, 'probe_snap_too_far'), (18, None, 503, 'probe_matrix_unusable'),
])
def test_road_health_requires_local_snap_and_two_road_directions(client, monkeypatch, snap_distance, reverse_duration, expected, reason):
    _configure_road_probe(monkeypatch)

    def get(url):
        assert url == 'http://osrm/table/v1/driving/2.350000,48.850000;2.410000,48.870000?annotations=distance,duration'
        return {'code': 'Ok', 'sources': [{'distance': snap_distance}, {'distance': 18}],
                'destinations': [{'distance': 18}, {'distance': 18}],
                'durations': [[0, 360], [reverse_duration, 0]], 'distances': [[0, 4600], [4500, 0]]}

    monkeypatch.setattr(road_health, '_get', get)
    response = client.get('/api/health/road')
    assert response.status_code == expected
    assert response.json()['dataset'] == 'test-region.osrm'
    assert response.json()['version'] == 'test-release'
    assert response.json()['status'] == ('ok' if expected == 200 else 'unavailable')
    assert response.json().get('reason') == reason


def test_road_health_reports_osrm_error_code_and_message(client, monkeypatch):
    _configure_road_probe(monkeypatch)
    monkeypatch.setattr(road_health, '_get', lambda url: {'code': 'NoRoute', 'message': 'No route found'})
    response = client.get('/api/health/road')
    assert response.status_code == 503
    assert response.json()['reason'] == 'osrm_error'
    assert response.json()['code'] == 'NoRoute'
    assert response.json()['message'] == 'No route found'


@pytest.mark.parametrize('body', [
    None,
    [],
    {},
    {'code': 'Ok'},
    {**_road_data(), 'sources': [{'distance': 18}]},
    {**_road_data(), 'sources': [{'distance': None}, {'distance': 18}]},
    {**_road_data(), 'destinations': [{'distance': 18}, {}]},
    {**_road_data(), 'distances': []},
    {**_road_data(), 'durations': []},
    {**_road_data(), 'distances': [[0, 4600]]},
    {**_road_data(), 'durations': [[0], [380, 0]]},
])
def test_road_health_reports_invalid_structure_or_empty_matrix(client, monkeypatch, body):
    _configure_road_probe(monkeypatch)
    monkeypatch.setattr(road_health, '_get', lambda url: body)
    response = client.get('/api/health/road')
    assert response.status_code == 503
    assert response.json()['status'] == 'unavailable'
    assert response.json()['reason'] == 'invalid_road_matrix'


@pytest.mark.parametrize('field, row, column, value', [
    ('distances', 0, 1, None), ('distances', 1, 0, 0), ('distances', 1, 0, -1),
    ('distances', 0, 1, float('nan')), ('durations', 1, 0, None),
    ('durations', 0, 1, 0), ('durations', 1, 0, float('inf')), ('durations', 0, 1, '360'),
])
def test_road_health_reports_unusable_bidirectional_values(client, monkeypatch, field, row, column, value):
    _configure_road_probe(monkeypatch)
    body = _road_data()
    body[field][row][column] = value
    monkeypatch.setattr(road_health, '_get', lambda url: body)
    response = client.get('/api/health/road')
    assert response.status_code == 503
    assert response.json()['reason'] == 'probe_matrix_unusable'


def test_road_health_malformed_json_is_invalid_matrix(client, monkeypatch):
    _configure_road_probe(monkeypatch)

    def get(url):
        raise ValueError('invalid JSON')

    monkeypatch.setattr(road_health, '_get', get)
    response = client.get('/api/health/road')
    assert response.status_code == 503
    assert response.json()['reason'] == 'invalid_road_matrix'


def test_tokens_unchanged():
    root = Path(__file__).resolve().parent.parent
    assert (root/'design/tokens.css').read_bytes() == (root/'web/src/styles/tokens.css').read_bytes()
