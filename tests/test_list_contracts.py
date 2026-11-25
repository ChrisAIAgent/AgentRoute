import pytest


@pytest.mark.parametrize('suffix',['','/drivers','/visits','/solutions'])
def test_list_shape_and_pagination(client,project,suffix):
    url='/api/projects' if not suffix else f"/api/projects/{project['id']}{suffix}"
    body=client.get(url,params={'limit':1,'offset':0}).json()
    assert set(body)=={'items','total','limit','offset'}
    assert body['limit']==1 and body['offset']==0
    assert isinstance(body['items'],list)
    assert client.get(url,params={'limit':0}).status_code==422
    assert client.get(url,params={'offset':-1}).status_code==422


def test_project_pages_are_disjoint(client,project):
    client.post('/api/projects',json={'name':'second','plan_date':'2026-11-17'})
    a=client.get('/api/projects?limit=1&offset=0').json()
    b=client.get('/api/projects?limit=1&offset=1').json()
    assert a['total']==b['total']==2
    assert a['items'][0]['id']!=b['items'][0]['id']
