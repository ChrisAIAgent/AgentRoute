from pathlib import Path


def test_health(client):
    assert client.get('/api/health').json() == {'status': 'ok', 'solver': 'ortools', 'solver_version':'9.15.6755'}
    response = client.get('/api/missing')
    assert response.status_code == 404
    assert response.json()['code'] == 'E_NOT_FOUND'


def test_tokens_unchanged():
    root = Path(__file__).resolve().parent.parent
    assert (root/'design/tokens.css').read_bytes() == (root/'web/src/styles/tokens.css').read_bytes()
