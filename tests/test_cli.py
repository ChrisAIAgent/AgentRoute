import base64
import io
import json

import httpx

from app.cli import Client, execute, main, parser, read_json


def test_json_usage_single_line(capsys):
    assert main(['--json','project','create'])==2
    captured=capsys.readouterr()
    assert len(captured.out.splitlines())==1
    assert json.loads(captured.out)['code']=='E_CLI_USAGE'


def test_default_client_targets_consolidated_port(monkeypatch):
    monkeypatch.delenv('DISPATCH_BASE_URL',raising=False)
    client=Client()
    try:
        assert str(client.http.base_url).rstrip('/')=='http://127.0.0.1:18000'
    finally:client.close()


def test_retry_keeps_same_write_key():
    client=Client('http://example.test')
    requests=[]
    def handler(request):
        requests.append(request)
        if len(requests)==1:raise httpx.ReadError('interrupted',request=request)
        return httpx.Response(202,json={'job_id':'one'})
    client.http.close()
    client.http=httpx.Client(base_url='http://example.test',transport=httpx.MockTransport(handler))
    try:
        assert client.request('POST','/projects/1/solve',json={})=={'job_id':'one'}
        assert requests[0].headers['Idempotency-Key']==requests[1].headers['Idempotency-Key']
    finally:client.close()


def test_agent_command_surface_exposes_planning_and_bulk_moves():
    args=parser().parse_args(['solution','move','12','--moves','[{"visit_id":3,"driver_id":4}]','--if-match','9'])
    assert args.command=='solution' and args.action=='move' and args.if_match=='9'
    planning=parser().parse_args(['planning','agent-preview','3','--body','@preview.json'])
    assert planning.command=='planning' and planning.action=='agent-preview'


def test_bulk_move_posts_json_and_version_header():
    client=Client('http://example.test')
    captured=[]
    def handler(request):
        captured.append(request)
        return httpx.Response(200,json={'id':13,'project_version':10})
    client.http.close()
    client.http=httpx.Client(base_url='http://example.test',transport=httpx.MockTransport(handler))
    try:
        args=parser().parse_args(['solution','move','12','--moves','[{"visit_id":3,"driver_id":4,"position":2}]','--if-match','9'])
        assert execute(client,args)=={'id':13,'project_version':10}
        assert captured[0].url.path=='/api/solutions/12/steps'
        assert captured[0].headers['If-Match']=='9'
        assert json.loads(captured[0].content)=={'moves':[{'visit_id':3,'driver_id':4,'position':2}]}
    finally:client.close()


def test_generic_api_writes_raw_export(tmp_path):
    client=Client('http://example.test')
    client.http.close()
    client.http=httpx.Client(base_url='http://example.test',transport=httpx.MockTransport(
        lambda request: httpx.Response(200,content=b'Visit Name,Driver Name\n1,A\n',headers={'content-type':'text/csv'})))
    try:
        target=tmp_path/'solution.csv'
        args=parser().parse_args(['api','GET','/projects/4/export/solution','--out',str(target)])
        result=execute(client,args)
        assert result['bytes']==target.stat().st_size
        assert target.read_bytes().startswith(b'Visit Name')
    finally:client.close()


def test_read_json_supports_stdin(monkeypatch):
    monkeypatch.setattr('sys.stdin',io.StringIO('{"name":"x"}'))
    assert read_json('-')=={'name':'x'}


def test_client_logs_in_with_environment_credentials(monkeypatch):
    monkeypatch.setenv('DISPATCH_AUTH_USER','dispatcher')
    monkeypatch.setenv('DISPATCH_AUTH_PASSWORD','secret')
    requests=[]
    def handler(request):
        requests.append(request)
        if request.url.path=='/api/session/login':
            return httpx.Response(200,json={'authenticated':True},headers={'set-cookie':'chrisdispatch_session=token; Path=/'})
        if 'chrisdispatch_session=token' not in request.headers.get('cookie',''):
            return httpx.Response(401,json={'code':'E_AUTH_REQUIRED','message':'Authentication required'})
        return httpx.Response(200,json={'id':1,'name':'Plan'})
    client=Client('http://example.test')
    client.http.close()
    client.http=httpx.Client(base_url='http://example.test',transport=httpx.MockTransport(handler))
    try:
        assert client.request('GET','/projects/1')=={'id':1,'name':'Plan'}
        assert [request.url.path for request in requests]==['/api/projects/1','/api/session/login','/api/projects/1']
        assert json.loads(requests[1].content)=={'username':'dispatcher','password':'secret'}
    finally:client.close()


def test_main_uses_session_auth_with_environment_credentials_and_custom_base_url(monkeypatch, capsys):
    monkeypatch.setenv('DISPATCH_AUTH_USER','dispatcher')
    monkeypatch.setenv('DISPATCH_AUTH_PASSWORD','secret')
    monkeypatch.delenv('DISPATCH_AUTH_PASS',raising=False)
    monkeypatch.delenv('DISPATCH_VERIFY',raising=False)
    requests=[]
    client_options=[]
    real_client=httpx.Client

    def handler(request):
        requests.append(request)
        if request.url.path=='/api/session/login':
            return httpx.Response(200,json={'authenticated':True},headers={'set-cookie':'chrisdispatch_session=token; Path=/'})
        if 'chrisdispatch_session=token' not in request.headers.get('cookie',''):
            return httpx.Response(401,json={'code':'E_AUTH_REQUIRED','message':'Authentication required'})
        return httpx.Response(200,json={'id':1,'name':'Plan'})

    def client_factory(*args,**kwargs):
        client_options.append(kwargs.copy())
        kwargs['transport']=httpx.MockTransport(handler)
        return real_client(*args,**kwargs)

    monkeypatch.setattr('app.cli.httpx.Client',client_factory)

    assert main(['--base-url','http://example.test','project','get','1'])==0
    assert json.loads(capsys.readouterr().out)=={'id':1,'name':'Plan'}
    assert [request.url.path for request in requests]==['/api/projects/1','/api/session/login','/api/projects/1']
    assert json.loads(requests[1].content)=={'username':'dispatcher','password':'secret'}
    assert requests[2].headers['cookie']=='chrisdispatch_session=token'
    assert all('authorization' not in request.headers for request in requests)
    assert client_options[0]['base_url']=='http://example.test'
    assert client_options[0]['auth'] is None
    assert client_options[0]['verify'] is True
    assert client_options[0]['timeout']==60


def test_main_uses_basic_auth_when_explicit_credentials_are_given(monkeypatch, capsys):
    monkeypatch.setenv('DISPATCH_AUTH_USER','environment-user')
    monkeypatch.setenv('DISPATCH_AUTH_PASSWORD','environment-password')
    requests=[]
    client_options=[]
    real_client=httpx.Client

    def handler(request):
        requests.append(request)
        return httpx.Response(200,json={'id':1,'name':'Plan'})

    def client_factory(*args,**kwargs):
        client_options.append(kwargs.copy())
        kwargs['transport']=httpx.MockTransport(handler)
        return real_client(*args,**kwargs)

    monkeypatch.setattr('app.cli.httpx.Client',client_factory)

    assert main(['--base-url','http://example.test','--verify','false','--timeout','12.5',
                 '--auth-user','cli-user','--auth-pass','cli-secret','project','get','1'])==0
    assert json.loads(capsys.readouterr().out)=={'id':1,'name':'Plan'}
    assert len(requests)==1
    assert requests[0].url.path=='/api/projects/1'
    expected=base64.b64encode(b'cli-user:cli-secret').decode('ascii')
    assert requests[0].headers['authorization']==f'Basic {expected}'
    assert client_options[0]['base_url']=='http://example.test'
    assert client_options[0]['auth']==('cli-user','cli-secret')
    assert client_options[0]['verify'] is False
    assert client_options[0]['timeout']==12.5
