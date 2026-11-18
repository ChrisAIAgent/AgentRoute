"""Thin HTTP CLI. All business writes continue through server services."""
import argparse
import json
import os
import sys
import time
import uuid
from pathlib import Path
import httpx


class CliError(Exception):
    def __init__(self,code,message,detail=None,exit_code=1):
        self.payload={'code':code,'message':message,'detail':detail or {}}
        self.exit_code=exit_code


class Parser(argparse.ArgumentParser):
    def error(self,message):
        raise CliError('E_CLI_USAGE',message,exit_code=2)


def parser():
    p=Parser(prog='dispatch')
    p.add_argument('--json',action='store_true')
    groups=p.add_subparsers(dest='command',required=True)
    groups.add_parser('health')
    project=groups.add_parser('project').add_subparsers(dest='action',required=True)
    listing=project.add_parser('list');paging(listing)
    create=project.add_parser('create')
    create.add_argument('--name',required=True);create.add_argument('--date',required=True)
    project.add_parser('get').add_argument('id',type=int)
    imp=groups.add_parser('import')
    imp.add_argument('--project',type=int,required=True)
    imp.add_argument('--kind',choices=['drivers','visits'],required=True)
    imp.add_argument('--file',required=True)
    imp.add_argument('--commit',action='store_true')
    solver=groups.add_parser('solve')
    solver.add_argument('--project',type=int,required=True)
    solver.add_argument('--time-limit',type=int,default=30)
    solver.add_argument('--wait',action='store_true')
    solution=groups.add_parser('solution').add_subparsers(dest='action',required=True)
    listing=solution.add_parser('list');listing.add_argument('--project',type=int,required=True);paging(listing)
    solution.add_parser('get').add_argument('id',type=int)
    solution.add_parser('activate').add_argument('id',type=int)
    for action in ('undo','redo','revert-to-solved'):
        solution.add_parser(action).add_argument('id',type=int)
    move=solution.add_parser('move');move.add_argument('id',type=int)
    move.add_argument('--visit',type=int,required=True)
    move.add_argument('--driver',type=int)
    move.add_argument('--position',type=int)
    return p


def paging(p):
    p.add_argument('--limit',type=int,default=50)
    p.add_argument('--offset',type=int,default=0)


class Client:
    def __init__(self,base_url=None):
        self.http=httpx.Client(base_url=(base_url or os.environ.get('DISPATCH_BASE_URL','http://127.0.0.1:8080')).rstrip('/'),timeout=40,trust_env=False)

    def close(self):self.http.close()

    def request(self,method,path,**kwargs):
        headers=kwargs.pop('headers',{})
        if method not in ('GET','HEAD'):
            headers.setdefault('Idempotency-Key',uuid.uuid4().hex)
        retryable=method=='GET' or path.endswith('/solve') or path.endswith('/imports/commit')
        for attempt in range(3 if retryable else 1):
            try:
                response=self.http.request(method,'/api'+path,headers=headers,**kwargs)
                break
            except httpx.TransportError as exc:
                if not retryable or attempt==2:
                    raise CliError('E_CONNECTION',str(exc))
                print('连接中断，重试相同请求',file=sys.stderr)
                time.sleep(.1*(attempt+1))
        try:data=response.json() if response.status_code!=204 else None
        except ValueError:raise CliError('E_RESPONSE','服务端未返回 JSON')
        if not response.is_success:
            raise CliError(data.get('code','E_HTTP'),data.get('message',response.reason_phrase),data.get('detail'),
                           2 if response.status_code in (400,404,409,422,428) else 1)
        return data

    def wait(self,path,terminal,seconds=120):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            try:job=self.request('GET',path)
            except CliError as exc:
                if path.startswith('/jobs/'):
                    exc.exit_code=3
                raise
            if job['state'] in terminal:return job
            time.sleep(.1)
        raise CliError('E_WAIT_TIMEOUT','等待作业超时',exit_code=3)


def execute(client,args):
    if args.command=='health':return client.request('GET','/health')
    if args.command=='project':
        if args.action=='list':return client.request('GET','/projects',params={'limit':args.limit,'offset':args.offset})
        if args.action=='create':return client.request('POST','/projects',json={'name':args.name,'plan_date':args.date})
        return client.request('GET',f'/projects/{args.id}')
    if args.command=='import':
        path=Path(args.file)
        try:
            with path.open('rb') as source:
                preview=client.request('POST',f'/projects/{args.project}/imports/preview',data={'kind':args.kind},files={'file':(path.name,source)})
        except OSError as exc:raise CliError('E_CLI_FILE',str(exc),exit_code=2)
        report=client.wait(f"/projects/{args.project}/imports/{preview['import_id']}",{'ready','failed'})
        if report['state']=='failed':raise CliError('E_IMPORT',report.get('error','导入失败'),exit_code=2)
        if report['blockers']:raise CliError('E_VALIDATION','存在阻断项',{'issues':report['issues']},2)
        if not args.commit:return report
        project=client.request('GET',f'/projects/{args.project}')
        return client.request('POST',f'/projects/{args.project}/imports/commit',json={'import_id':preview['import_id']},headers={'If-Match':str(project['version'])})
    if args.command=='solve':
        job=client.request('POST',f'/projects/{args.project}/solve',json={'options':{'time_limit_s':args.time_limit}})
        if not args.wait:return job
        final=client.wait(f"/jobs/{job['job_id']}",{'succeeded','failed','cancelled'})
        if final['state']!='succeeded':raise CliError('E_JOB_FAILED','作业未成功',final,3)
        return {**final['result'],'job_id':job['job_id']}
    if args.command=='solution':
        if args.action=='list':return client.request('GET',f'/projects/{args.project}/solutions',params={'limit':args.limit,'offset':args.offset})
        solution=client.request('GET',f'/solutions/{args.id}')
        if args.action=='get':return solution
        project=client.request('GET',f"/projects/{solution['project_id']}")
        if args.action=='move':
            return client.request('PATCH',f'/solutions/{args.id}/steps',json={'moves':[{'visit_id':args.visit,'driver_id':args.driver,'position':args.position}]},headers={'If-Match':str(project['version'])})
        if args.action in ('undo','redo','revert-to-solved'):
            return client.request('POST',f'/solutions/{args.id}/{args.action}',headers={'If-Match':str(project['version'])})
        return client.request('POST',f'/solutions/{args.id}/activate',headers={'If-Match':str(project['version'])})


def main(argv=None):
    argv=list(sys.argv[1:] if argv is None else argv)
    as_json='--json' in argv
    argv=[arg for arg in argv if arg!='--json']
    client=None
    try:
        args=parser().parse_args(argv)
        client=Client()
        result=execute(client,args)
        print(json.dumps(result,ensure_ascii=True,separators=(',',':') if as_json else None,indent=None if as_json else 2))
        return 0
    except CliError as exc:
        if as_json:print(json.dumps(exc.payload,ensure_ascii=True,separators=(',',':')))
        else:print(f"{exc.payload['code']}: {exc.payload['message']}",file=sys.stderr)
        return exc.exit_code
    finally:
        if client:client.close()


if __name__=='__main__':
    sys.exit(main())
