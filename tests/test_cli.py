import json
import httpx
from app.cli import Client,main


def test_json_usage_single_line(capsys):
    assert main(['--json','project','create'])==2
    captured=capsys.readouterr()
    assert len(captured.out.splitlines())==1
    assert json.loads(captured.out)['code']=='E_CLI_USAGE'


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
