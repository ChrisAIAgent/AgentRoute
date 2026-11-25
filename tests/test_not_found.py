import pytest


@pytest.mark.parametrize('method,path', [
    ('get', '/api/nope'),
    ('get', '/api/projects/999999999'),
    ('patch', '/api/visits/999999999'),
])
def test_not_found_contract(client, method, path):
    response = getattr(client, method)(path, **({'json': {}} if method == 'patch' else {}))
    assert response.status_code == 404
    assert response.json()['code'] == 'E_NOT_FOUND'
