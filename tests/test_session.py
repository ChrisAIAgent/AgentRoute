import pytest
from fastapi.testclient import TestClient

from app.main import create_app


def app_client(tmp_path, monkeypatch, *, user='', password='', secure='', client_addr=('testclient', 50000)):
    monkeypatch.setenv('CHRISDISPATCH_AUTH_USER', user)
    monkeypatch.setenv('CHRISDISPATCH_AUTH_PASSWORD', password)
    monkeypatch.setenv('CHRISDISPATCH_AUTH_SECURE', secure)
    return TestClient(create_app(f"sqlite:///{(tmp_path / 'session.db').as_posix()}"), client=client_addr)


def test_unconfigured_auth_allows_api(tmp_path, monkeypatch):
    with app_client(tmp_path, monkeypatch) as client:
        assert client.get('/api/session').json() == {'authenticated': True, 'enabled': False}
        response = client.post('/api/projects', json={'name': 'open', 'plan_date': '2026-11-27'})
        assert response.status_code == 201


@pytest.mark.parametrize('user,password', [('user', ''), ('', 'password')])
def test_partial_credentials_fail_startup(tmp_path, monkeypatch, user, password):
    with pytest.raises(RuntimeError, match='both'):
        app_client(tmp_path, monkeypatch, user=user, password=password)


def test_secure_mode_requires_credentials(tmp_path, monkeypatch):
    with pytest.raises(RuntimeError, match='requires login'):
        app_client(tmp_path, monkeypatch, secure='1')


def test_login_cookie_and_logout(tmp_path, monkeypatch):
    with app_client(tmp_path, monkeypatch, user='dispatcher', password='secret') as client:
        assert client.get('/api/session').json() == {'authenticated': False, 'enabled': True}
        assert client.post('/api/projects', json={'name': 'locked', 'plan_date': '2026-11-27'}).status_code == 401
        response = client.post('/api/session/login', json={'username': 'dispatcher', 'password': 'secret'})
        assert response.status_code == 200
        assert 'HttpOnly' in response.headers['set-cookie']
        assert client.post('/api/projects', json={'name': 'open', 'plan_date': '2026-11-27'}).status_code == 201
        assert client.post('/api/session/logout').status_code == 200
        assert client.post('/api/projects', json={'name': 'locked', 'plan_date': '2026-11-27'}).status_code == 401


def test_cross_site_write_is_denied(tmp_path, monkeypatch):
    with app_client(tmp_path, monkeypatch) as client:
        response = client.post('/api/projects', json={'name': 'forged', 'plan_date': '2026-11-27'},
                               headers={'sec-fetch-site': 'cross-site'})
        assert response.status_code == 403


def test_failed_logins_are_limited_and_success_clears_failures(tmp_path, monkeypatch):
    with app_client(tmp_path, monkeypatch, user='dispatcher', password='secret') as client:
        for _ in range(4):
            assert client.post('/api/session/login', json={'username': 'dispatcher', 'password': 'wrong'}).status_code == 401
        assert client.post('/api/session/login', json={'username': 'dispatcher', 'password': 'secret'}).status_code == 200
        client.post('/api/session/logout')
        for _ in range(5):
            assert client.post('/api/session/login', json={'username': 'dispatcher', 'password': 'wrong'}).status_code == 401
        limited = client.post('/api/session/login', json={'username': 'dispatcher', 'password': 'secret'})
        assert limited.status_code == 429
        assert limited.json()['code'] == 'E_RATE_LIMITED'
        assert limited.headers['Retry-After'] == '60'


def test_rate_limit_uses_forwarded_ip_only_from_trusted_proxy(tmp_path, monkeypatch):
    with app_client(tmp_path, monkeypatch, user='dispatcher', password='secret', client_addr=('127.0.0.1', 50000)) as client:
        for _ in range(5):
            client.post('/api/session/login', json={'username': 'dispatcher', 'password': 'wrong'},
                        headers={'x-forwarded-for': '203.0.113.10'})
        assert client.post('/api/session/login', json={'username': 'dispatcher', 'password': 'secret'},
                           headers={'x-forwarded-for': '203.0.113.10'}).status_code == 429
        assert client.post('/api/session/login', json={'username': 'dispatcher', 'password': 'secret'},
                           headers={'x-forwarded-for': '203.0.113.11'}).status_code == 200

    with app_client(tmp_path, monkeypatch, user='dispatcher', password='secret', client_addr=('8.8.8.8', 50000)) as client:
        for index in range(5):
            client.post('/api/session/login', json={'username': 'dispatcher', 'password': 'wrong'},
                        headers={'x-forwarded-for': f'203.0.113.{index + 20}'})
        assert client.post('/api/session/login', json={'username': 'dispatcher', 'password': 'secret'},
                           headers={'x-forwarded-for': '203.0.113.99'}).status_code == 429
