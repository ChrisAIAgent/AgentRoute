from app import cli
from test_solution_moves import seed, patch


def test_cli_undo_calls_same_http_contract(client,project,monkeypatch,capsys):
    initial=seed(client,project)
    vid=initial['drivers'][0]['steps'][1]['visit_id']
    edited=patch(client,initial,[dict(visit_id=vid,driver_id=None)]).json()
    paths=[]
    class Proxy:
        def request(self,method,path,**kwargs):
            paths.append((method,path))
            r=client.request(method,'/api'+path,**kwargs)
            assert r.status_code==200,r.text
            return r.json()
        def close(self):pass
    monkeypatch.setattr(cli,'Client',Proxy)
    assert cli.main(['solution','undo',str(edited['id']),'--json'])==0
    import json
    restored=json.loads(capsys.readouterr().out)
    assert restored['id']==initial['id']
    assert paths[-1]==('POST',f"/solutions/{edited['id']}/undo")
