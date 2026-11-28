"""Thin HTTP CLI. All business writes continue through server services."""
import argparse
import hashlib
import json
import os
import sys
import time
import uuid
from pathlib import Path

import httpx


class CliError(Exception):
    def __init__(self, code, message, detail=None, exit_code=1):
        self.payload = {'code': code, 'message': message, 'detail': detail or {}}
        self.exit_code = exit_code


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise CliError('E_CLI_USAGE', message, exit_code=2)


def paging(parser):
    parser.add_argument('--limit', type=int, default=50)
    parser.add_argument('--offset', type=int, default=0)


def body_arg(parser, required=False, schema=None):
    action = parser.add_argument('--body', required=required, help='JSON 字符串或 @文件路径')
    action.content_schema = {'$ref': f'#/components/schemas/{schema}'} if schema else {}
    return action


def version_arg(parser, required=True):
    parser.add_argument('--if-match', required=required, help='项目或规划文档版本')


def parser():
    p = Parser(prog='dispatch')
    p.add_argument('--json', action='store_true')
    p.add_argument('--base-url', help='服务地址，默认读取 DISPATCH_BASE_URL')
    p.add_argument('--auth-user', help='Basic Auth 用户，默认读取 DISPATCH_AUTH_USER')
    p.add_argument('--auth-pass', help='Basic Auth 密码，默认读取 DISPATCH_AUTH_PASS')
    p.add_argument('--verify', help='TLS 校验：true/false 或 CA 证书路径')
    p.add_argument('--timeout', type=float, default=60)
    groups = p.add_subparsers(dest='command', required=True)

    groups.add_parser('health', help='读取服务健康状态')
    groups.add_parser('schema', help='读取机器可读的 CLI 与 REST 操作清单')
    openapi = groups.add_parser('openapi', help='读取 OpenAPI JSON')
    openapi.add_argument('--out', help='将 OpenAPI 写入文件')
    api = groups.add_parser('api', help='调用任意 REST 接口')
    api.add_argument('method', choices=['GET', 'POST', 'PATCH', 'DELETE', 'PUT'])
    api.add_argument('path', help='例如 /projects/4，不需要 /api 前缀')
    body_arg(api)
    version_arg(api, required=False)
    api.add_argument('--idempotency-key')
    api.add_argument('--out', help='将响应原始字节写入文件')

    project = groups.add_parser('project', help='项目管理').add_subparsers(dest='action', required=True)
    listing = project.add_parser('list', help='列出项目'); paging(listing)
    create = project.add_parser('create', help='创建项目')
    create.add_argument('--name', required=True); create.add_argument('--date', required=True)
    create.add_argument('--timezone', default='America/Toronto')
    create.add_argument('--distance-unit', choices=['km', 'mi'], default='km')
    project.add_parser('get', help='读取项目').add_argument('id', type=int)
    patch = project.add_parser('patch', help='修改项目'); patch.add_argument('id', type=int); body_arg(patch, required=True, schema='ProjectPatch'); version_arg(patch)
    delete = project.add_parser('delete', help='删除项目'); delete.add_argument('id', type=int); version_arg(delete)
    duplicate = project.add_parser('duplicate', help='复制项目'); duplicate.add_argument('id', type=int); duplicate.add_argument('--name', required=True)

    imp = groups.add_parser('import', help='预览或提交导入司机、停点')
    imp.add_argument('--project', type=int, required=True)
    imp.add_argument('--kind', choices=['drivers', 'visits'], required=True)
    imp.add_argument('--file', required=True)
    imp.add_argument('--commit', action='store_true')
    imp.add_argument('--if-match')

    driver = groups.add_parser('driver', help='司机班次管理').add_subparsers(dest='action', required=True)
    listing = driver.add_parser('list', help='列出司机'); listing.add_argument('--project', type=int, required=True); paging(listing)
    create = driver.add_parser('create', help='创建司机'); create.add_argument('--project', type=int, required=True); body_arg(create, required=True, schema='DriverCreate'); version_arg(create)
    patch = driver.add_parser('patch', help='修改司机'); patch.add_argument('id', type=int); body_arg(patch, required=True, schema='DriverPatch'); version_arg(patch)
    delete = driver.add_parser('delete', help='删除司机'); delete.add_argument('id', type=int); version_arg(delete)
    lock = driver.add_parser('lock', help='批量锁定或解锁司机'); lock.add_argument('--project', type=int, required=True); lock.add_argument('--driver', type=int, action='append', default=[]); lock.add_argument('--locked', choices=['true', 'false'], required=True); version_arg(lock)
    dispatch = driver.add_parser('dispatch', help='更新司机派单状态'); dispatch.add_argument('id', type=int); dispatch.add_argument('--status', choices=['WAITING_FOR_DISPATCH', 'DISPATCHED'], required=True); version_arg(dispatch)

    visit = groups.add_parser('visit', help='停点管理').add_subparsers(dest='action', required=True)
    listing = visit.add_parser('list', help='列出停点'); listing.add_argument('--project', type=int, required=True); listing.add_argument('--q', default=''); paging(listing)
    patch = visit.add_parser('patch', help='修改停点'); patch.add_argument('id', type=int); body_arg(patch, required=True, schema='VisitPatch'); version_arg(patch)
    delete = visit.add_parser('delete', help='删除停点'); delete.add_argument('id', type=int); version_arg(delete)

    settings = groups.add_parser('settings', help='项目设置').add_subparsers(dest='action', required=True)
    settings.add_parser('get', help='读取项目设置').add_argument('project', type=int)
    patch = settings.add_parser('patch', help='修改项目设置'); patch.add_argument('project', type=int); body_arg(patch, required=True, schema='ProjectSettings'); version_arg(patch)

    solver = groups.add_parser('solve', help='启动求解，可等待作业完成')
    solver.add_argument('--project', type=int, required=True)
    solver.add_argument('--time-limit', type=int, default=30)
    solver.add_argument('--seed', type=int, default=0)
    solver.add_argument('--wait', action='store_true')
    solver.add_argument('--follow', action='store_true')

    job = groups.add_parser('job', help='异步作业').add_subparsers(dest='action', required=True)
    job.add_parser('get', help='读取作业状态').add_argument('id')
    job.add_parser('cancel', help='取消作业').add_argument('id')

    solution = groups.add_parser('solution', help='方案编辑与优化').add_subparsers(dest='action', required=True)
    listing = solution.add_parser('list', help='列出方案'); listing.add_argument('--project', type=int, required=True); paging(listing)
    solution.add_parser('get', help='读取方案').add_argument('id', type=int)
    for action in ('activate', 'undo', 'redo', 'revert-to-solved', 'force-schedule-all'):
        labels = {
            'activate': '激活方案',
            'undo': '撤销上次方案修改',
            'redo': '重做已撤销的方案修改',
            'revert-to-solved': '回退到最近求解结果',
            'force-schedule-all': '将所有停点强制排入班次',
        }
        command = solution.add_parser(action, help=labels[action]); command.add_argument('id', type=int); version_arg(command, required=False)
    move = solution.add_parser('move', help='移动或批量移动停点'); move.add_argument('id', type=int)
    move.add_argument('--visit', type=int); move.add_argument('--driver', type=int); move.add_argument('--position', type=int)
    moves = move.add_argument('--moves', help='批量 moves JSON 或 @文件')
    moves.content_schema = {'type': 'array', 'items': {'$ref': '#/components/schemas/Move'}}
    version_arg(move, required=False)
    optimize = solution.add_parser('optimize', help='优化指定司机路线'); optimize.add_argument('id', type=int); optimize.add_argument('--driver', type=int, action='append', required=True); version_arg(optimize, required=False)
    assign = solution.add_parser('assign-optimize', help='分配停点并优化'); assign.add_argument('id', type=int); assign.add_argument('--visit', type=int, action='append', required=True); assign.add_argument('--driver', type=int, required=True); version_arg(assign, required=False)
    gap = solution.add_parser('best-gap', help='查找最佳插入位置'); gap.add_argument('id', type=int); gap.add_argument('--visit', type=int, action='append', required=True); gap.add_argument('--driver', type=int, required=True); version_arg(gap, required=False)
    swap = solution.add_parser('swap', help='交换两名司机路线'); swap.add_argument('id', type=int); swap.add_argument('--driver-a', type=int, required=True); swap.add_argument('--driver-b', type=int, required=True); version_arg(swap, required=False)

    export = groups.add_parser('export', help='导出方案或汇总 CSV')
    export.add_argument('--project', type=int, required=True)
    export.add_argument('--kind', choices=['solution', 'summary', 'all'], required=True)
    export.add_argument('--out', required=True)

    activity = groups.add_parser('agent-activity', help='上报 Agent 分单进度')
    activity.add_argument('--project', type=int, required=True)
    activity.add_argument('--phase', choices=['preparing', 'assigning', 'optimizing', 'completed', 'paused'], required=True)
    activity.add_argument('--driver', default='')
    activity.add_argument('--batch', type=int, default=0)
    activity.add_argument('--batches', type=int, default=0)
    activity.add_argument('--note', default='')

    planning = groups.add_parser('planning', help='规划文档管理').add_subparsers(dest='action', required=True)
    planning.add_parser('list', help='列出规划文档')
    create = planning.add_parser('create', help='创建规划文档'); body_arg(create, required=True, schema='PlanningDocumentCreate')
    planning.add_parser('get', help='读取规划文档').add_argument('id', type=int)
    patch = planning.add_parser('patch', help='修改规划文档'); patch.add_argument('id', type=int); body_arg(patch, required=True, schema='PlanningDocumentPatch'); version_arg(patch)
    delete = planning.add_parser('delete', help='删除规划文档'); delete.add_argument('id', type=int); version_arg(delete)
    confirm = planning.add_parser('confirm', help='确认规划文档'); confirm.add_argument('id', type=int); version_arg(confirm)
    preview = planning.add_parser('agent-preview', help='预览 Agent 区域修改'); preview.add_argument('id', type=int); body_arg(preview, required=True, schema='PlanningAgentRequest')
    apply = planning.add_parser('agent-apply', help='应用 Agent 区域修改'); apply.add_argument('id', type=int); body_arg(apply, required=True, schema='PlanningAgentRequest'); version_arg(apply)
    return p


class Client:
    def __init__(self, base_url=None, auth=None, verify=None, timeout=60):
        self.session_auth = None
        if auth is None:
            user = os.environ.get('DISPATCH_AUTH_USER')
            password = os.environ.get('DISPATCH_AUTH_PASSWORD') or os.environ.get('DISPATCH_AUTH_PASS')
            if user and password:
                self.session_auth = (user, password)
        if verify is None:
            value = os.environ.get('DISPATCH_VERIFY', 'true')
            verify = False if value.lower() == 'false' else True if value.lower() == 'true' else value
        self.http = httpx.Client(
            base_url=(base_url or os.environ.get('DISPATCH_BASE_URL', 'http://127.0.0.1:18000')).rstrip('/'),
            auth=auth, verify=verify, timeout=timeout, trust_env=False,
        )

    def close(self):
        self.http.close()

    def login(self):
        if not self.session_auth:
            raise CliError('E_AUTH_CONFIG', '请同时配置 DISPATCH_AUTH_USER 和 DISPATCH_AUTH_PASSWORD')
        try:
            response = self.http.post('/api/session/login', json={'username': self.session_auth[0], 'password': self.session_auth[1]})
            data = response.json()
        except (httpx.TransportError, ValueError) as exc:
            raise CliError('E_CONNECTION', str(exc)) from exc
        if not response.is_success:
            raise CliError(data.get('code', 'E_HTTP'), data.get('message', response.reason_phrase), data.get('detail'),
                           2 if response.status_code in (400, 401, 403, 422, 429) else 1)
        return data

    def request(self, method, path, *, raw=False, api_prefix=True, **kwargs):
        headers = kwargs.pop('headers', {})
        if method not in ('GET', 'HEAD'):
            headers.setdefault('Idempotency-Key', uuid.uuid4().hex)
        retryable = method in ('GET', 'HEAD') or path.endswith('/solve') or path.endswith('/imports/commit')
        for attempt in range(3 if retryable else 1):
            try:
                url = ('/api' if api_prefix else '') + path
                response = self.http.request(method, url, headers=headers, **kwargs)
                break
            except httpx.TransportError as exc:
                if not retryable or attempt == 2:
                    raise CliError('E_CONNECTION', str(exc))
                print('连接中断，重试相同请求', file=sys.stderr)
                time.sleep(.1 * (attempt + 1))
        if response.status_code == 401 and self.session_auth and path != '/session/login':
            self.login()
            try:
                response = self.http.request(method, url, headers=headers, **kwargs)
            except httpx.TransportError as exc:
                raise CliError('E_CONNECTION', str(exc)) from exc
        if raw and response.is_success:
            return response.content
        try:
            data = response.json() if response.status_code != 204 else None
        except ValueError:
            if raw and response.is_success:
                return response.content
            if not response.is_success:
                raise CliError('E_HTTP', f'HTTP {response.status_code}: {response.text[:200]}',
                               2 if response.status_code in (400, 401, 403, 404, 409, 422, 428) else 1)
            raise CliError('E_RESPONSE', '服务端未返回 JSON')
        if not response.is_success:
            if not isinstance(data, dict):
                raise CliError('E_HTTP', f'HTTP {response.status_code}: {response.text[:200]}',
                               2 if response.status_code in (400, 401, 403, 404, 409, 422, 428) else 1)
            raise CliError(data.get('code', 'E_HTTP'), data.get('message', response.reason_phrase), data.get('detail'),
                           2 if response.status_code in (400, 404, 409, 422, 428) else 1)
        return data

    def wait(self, path, terminal, seconds=120, follow=False):
        deadline = time.monotonic() + seconds
        while True:
            try:
                job = self.request('GET', path)
            except CliError as exc:
                if path.startswith('/jobs/'):
                    exc.exit_code = 3
                raise
            if follow:
                print(json.dumps({'state': job.get('state'), 'done': job.get('done'), 'total': job.get('total')}, ensure_ascii=False), file=sys.stderr)
            if job['state'] in terminal:
                return job
            if time.monotonic() >= deadline:
                raise CliError('E_WAIT_TIMEOUT', '等待作业超时', exit_code=3)
            time.sleep(.2)


def read_json(value):
    if value is None:
        return None
    try:
        if value == '-':
            text = sys.stdin.read()
        else:
            text = Path(value[1:]).read_text(encoding='utf-8') if value.startswith('@') else value
        return json.loads(text)
    except (OSError, ValueError) as exc:
        raise CliError('E_CLI_INPUT', f'无法读取 JSON: {exc}', exit_code=2)


def write_raw(path, content):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return {'path': str(target.resolve()), 'bytes': len(content), 'sha256': hashlib.sha256(content).hexdigest()}


def solution_version(client, solution_id, expected=None):
    if expected is not None:
        return expected
    solution = client.request('GET', f'/solutions/{solution_id}')
    project = client.request('GET', f"/projects/{solution['project_id']}")
    return str(project['version'])


def execute(client, args):
    if args.command == 'health':
        return client.request('GET', '/health')
    if args.command == 'schema':
        return client.request('GET', '/schema')
    if args.command == 'openapi':
        content = client.request('GET', '/openapi.json', raw=True, api_prefix=False)
        return write_raw(args.out, content) if args.out else json.loads(content)
    if args.command == 'api':
        if not args.path.startswith('/') or args.path.startswith('/api/'):
            raise CliError('E_CLI_USAGE', 'path 必须以 / 开头且不含 /api 前缀', exit_code=2)
        headers = {}
        if args.if_match is not None:
            headers['If-Match'] = args.if_match
        if args.idempotency_key:
            headers['Idempotency-Key'] = args.idempotency_key
        result = client.request(args.method, args.path, json=read_json(args.body), headers=headers, raw=args.out is not None)
        return write_raw(args.out, result) if args.out else result
    if args.command == 'project':
        if args.action == 'list':
            return client.request('GET', '/projects', params={'limit': args.limit, 'offset': args.offset})
        if args.action == 'create':
            return client.request('POST', '/projects', json={'name': args.name, 'plan_date': args.date, 'timezone': args.timezone, 'distance_unit': args.distance_unit})
        if args.action == 'get':
            return client.request('GET', f'/projects/{args.id}')
        if args.action == 'patch':
            return client.request('PATCH', f'/projects/{args.id}', json=read_json(args.body), headers={'If-Match': args.if_match})
        if args.action == 'delete':
            return client.request('DELETE', f'/projects/{args.id}', headers={'If-Match': args.if_match})
        return client.request('POST', f'/projects/{args.id}/duplicate', json={'name': args.name})
    if args.command == 'import':
        path = Path(args.file)
        try:
            with path.open('rb') as source:
                preview = client.request('POST', f'/projects/{args.project}/imports/preview', data={'kind': args.kind}, files={'file': (path.name, source)})
        except OSError as exc:
            raise CliError('E_CLI_FILE', str(exc), exit_code=2)
        report = client.wait(f"/projects/{args.project}/imports/{preview['import_id']}", {'ready', 'failed'})
        if report['state'] == 'failed':
            raise CliError('E_IMPORT', report.get('error', '导入失败'), exit_code=2)
        if report['blockers']:
            raise CliError('E_VALIDATION', '存在阻断项', {'issues': report['issues']}, 2)
        if not args.commit:
            return report
        if not args.if_match:
            raise CliError('E_CLI_USAGE', '提交导入需要 --if-match', exit_code=2)
        return client.request('POST', f'/projects/{args.project}/imports/commit', json={'import_id': preview['import_id']}, headers={'If-Match': args.if_match})
    if args.command == 'driver':
        if args.action == 'list':
            return client.request('GET', f'/projects/{args.project}/drivers', params={'limit': args.limit, 'offset': args.offset})
        if args.action == 'create':
            return client.request('POST', f'/projects/{args.project}/drivers', json=read_json(args.body), headers={'If-Match': args.if_match})
        if args.action == 'patch':
            return client.request('PATCH', f'/drivers/{args.id}', json=read_json(args.body), headers={'If-Match': args.if_match})
        if args.action == 'delete':
            return client.request('DELETE', f'/drivers/{args.id}', headers={'If-Match': args.if_match})
        if args.action == 'lock':
            return client.request('POST', f'/projects/{args.project}/drivers/lock', json={'driver_ids': args.driver, 'locked': args.locked == 'true'}, headers={'If-Match': args.if_match})
        return client.request('PATCH', f'/drivers/{args.id}/dispatch', json={'status': args.status}, headers={'If-Match': args.if_match})
    if args.command == 'visit':
        if args.action == 'list':
            return client.request('GET', f'/projects/{args.project}/visits', params={'q': args.q, 'limit': args.limit, 'offset': args.offset})
        if args.action == 'patch':
            return client.request('PATCH', f'/visits/{args.id}', json=read_json(args.body), headers={'If-Match': args.if_match})
        return client.request('DELETE', f'/visits/{args.id}', headers={'If-Match': args.if_match})
    if args.command == 'settings':
        if args.action == 'get':
            return client.request('GET', f'/projects/{args.project}/settings')
        return client.request('PATCH', f'/projects/{args.project}/settings', json=read_json(args.body), headers={'If-Match': args.if_match})
    if args.command == 'solve':
        job = client.request('POST', f'/projects/{args.project}/solve', json={'options': {'time_limit_s': args.time_limit, 'seed': args.seed}})
        if not args.wait:
            return job
        final = client.wait(f"/jobs/{job['job_id']}", {'succeeded', 'failed', 'cancelled'}, follow=args.follow)
        if final['state'] != 'succeeded':
            raise CliError('E_JOB_FAILED', '作业未成功', final, 3)
        return {**final['result'], 'job_id': job['job_id']}
    if args.command == 'job':
        if args.action == 'get':
            return client.request('GET', f'/jobs/{args.id}')
        return client.request('DELETE', f'/jobs/{args.id}')
    if args.command == 'solution':
        if args.action == 'list':
            return client.request('GET', f'/projects/{args.project}/solutions', params={'limit': args.limit, 'offset': args.offset})
        if args.action == 'get':
            return client.request('GET', f'/solutions/{args.id}')
        if args.action == 'move':
            moves = read_json(args.moves) if args.moves else [{'visit_id': args.visit, 'driver_id': args.driver, 'position': args.position}]
            if not moves or any('visit_id' not in item for item in moves):
                raise CliError('E_CLI_USAGE', 'move 需要 --moves 或 --visit', exit_code=2)
            return client.request('PATCH', f'/solutions/{args.id}/steps', json={'moves': moves}, headers={'If-Match': solution_version(client, args.id, args.if_match)})
        if args.action == 'optimize':
            return client.request('POST', f'/solutions/{args.id}/optimize-routes', json={'driver_ids': args.driver}, headers={'If-Match': solution_version(client, args.id, args.if_match)})
        if args.action == 'assign-optimize':
            return client.request('POST', f'/solutions/{args.id}/assign-and-optimize', json={'visit_ids': args.visit, 'driver_ids': [args.driver]}, headers={'If-Match': solution_version(client, args.id, args.if_match)})
        if args.action == 'best-gap':
            return client.request('POST', f'/solutions/{args.id}/best-gap', json={'visit_ids': args.visit, 'driver_ids': [args.driver]}, headers={'If-Match': solution_version(client, args.id, args.if_match)})
        if args.action == 'swap':
            return client.request('POST', f'/solutions/{args.id}/swap-route', json={'driver_a': args.driver_a, 'driver_b': args.driver_b}, headers={'If-Match': solution_version(client, args.id, args.if_match)})
        if args.action == 'force-schedule-all':
            return client.request('POST', f'/solutions/{args.id}/force-schedule-all', headers={'If-Match': solution_version(client, args.id, args.if_match)})
        return client.request('POST', f'/solutions/{args.id}/{args.action}', headers={'If-Match': solution_version(client, args.id, args.if_match)})
    if args.command == 'export':
        content = client.request('GET', f'/projects/{args.project}/export/{args.kind}', raw=True)
        target = Path(args.out)
        if target.suffix.lower() != '.csv':
            target = target / f'project-{args.project}-{args.kind}.csv'
        return write_raw(target, content)
    if args.command == 'agent-activity':
        return client.request('PUT', f'/projects/{args.project}/agent-activity', json={
            'phase': args.phase, 'driver': args.driver, 'batch': args.batch, 'batches': args.batches, 'note': args.note,
        })
    if args.command == 'planning':
        if args.action == 'list':
            return client.request('GET', '/planning/documents')
        if args.action == 'create':
            return client.request('POST', '/planning/documents', json=read_json(args.body))
        if args.action == 'get':
            return client.request('GET', f'/planning/documents/{args.id}')
        if args.action == 'patch':
            return client.request('PATCH', f'/planning/documents/{args.id}', json=read_json(args.body), headers={'If-Match': args.if_match})
        if args.action == 'delete':
            return client.request('DELETE', f'/planning/documents/{args.id}', headers={'If-Match': args.if_match})
        if args.action == 'confirm':
            return client.request('POST', f'/planning/documents/{args.id}/confirm', headers={'If-Match': args.if_match})
        if args.action == 'agent-preview':
            return client.request('POST', f'/planning/documents/{args.id}/agent/preview', json=read_json(args.body))
        return client.request('POST', f'/planning/documents/{args.id}/agent/apply', json=read_json(args.body), headers={'If-Match': args.if_match})
    raise CliError('E_CLI_USAGE', '未知命令', exit_code=2)


def parse_verify(value):
    value = value or os.environ.get('DISPATCH_VERIFY', 'true')
    return False if value.lower() == 'false' else True if value.lower() == 'true' else value


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = '--json' in argv
    argv = [arg for arg in argv if arg != '--json']
    client = None
    try:
        args = parser().parse_args(argv)
        user = args.auth_user or os.environ.get('DISPATCH_AUTH_USER')
        password = args.auth_pass or os.environ.get('DISPATCH_AUTH_PASS')
        if args.base_url or args.auth_user or args.auth_pass or args.verify or args.timeout != 60:
            client = Client(args.base_url, auth=(user, password) if user else None,
                            verify=parse_verify(args.verify), timeout=args.timeout)
        else:
            client = Client()
        result = execute(client, args)
        print(json.dumps(result, ensure_ascii=True, separators=(',', ':') if as_json else None, indent=None if as_json else 2))
        return 0
    except CliError as exc:
        if as_json:
            print(json.dumps(exc.payload, ensure_ascii=True, separators=(',', ':')))
        else:
            print(f"{exc.payload['code']}: {exc.payload['message']}", file=sys.stderr)
        return exc.exit_code
    finally:
        if client:
            client.close()


if __name__ == '__main__':
    sys.exit(main())
