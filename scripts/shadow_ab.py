"""Run on the evaluator, outside the Hermes sandbox. All HTTP requests are GET."""
import argparse
import hashlib
from hmac import compare_digest, digest
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener


class RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')


def write_once(path, value):
    with path.open('xb') as stream:
        stream.write(canonical(value) + b'\n')


def read(path):
    return json.loads(path.read_bytes())


def endpoint(value):
    url = urlparse(value)
    if (not url.hostname or url.username or url.password or url.path not in ('', '/')
            or url.params or url.query or url.fragment or (url.scheme != 'https'
                 and not (url.scheme == 'http' and url.hostname in ('127.0.0.1', 'localhost', '::1')))):
        raise ValueError('Use an HTTPS origin or a loopback HTTP origin')
    return value.rstrip('/')


def fetch(origin, token, path, params):
    req = Request(f'{origin}{path}?{urlencode(params)}', headers={'Authorization':f'Bearer {token}'}, method='GET')
    with build_opener(RejectRedirects()).open(req, timeout=30) as response:
        return response.read()


def event_pages(origin, token, case, start, limit):
    received = []
    cursor = start
    while True:
        rows = json.loads(fetch(origin, token, f'/api/projects/{case["project_id"]}/plan-edits',
                               {'after_id':cursor,'through_id':limit,'include':'delta','limit':50}))
        events = rows['items']
        for e in events:
            if e['project_id'] != case['project_id'] or not cursor < e['id'] <= limit:
                raise ValueError('Server returned an event outside this case')
            cursor = e['id']
        received.extend(events)
        if not rows['has_more']:
            return received
        if not events:
            raise ValueError('Replay cursor stalled')


def freeze(run, prediction_file, key):
    evidence = run/'evidence.json'
    if (run/'outcome.json').exists():
        raise ValueError('Outcome has already been opened')
    verify_shots(run, read(evidence))
    prediction = prediction_file.read_text(encoding='utf-8-sig').strip()
    if not prediction:
        raise ValueError('Prediction is empty')
    record = {'prediction':prediction, 'evidence_sha256':hashlib.sha256(evidence.read_bytes()).hexdigest()}
    write_once(run/'frozen.json',{**record,'signature':digest(key,canonical(record),'sha256').hex()})


def verify(run, key):
    payload = read(run/'frozen.json')
    signature = payload.pop('signature')
    evidence = (run/'evidence.json').read_bytes()
    if (not compare_digest(digest(key,canonical(payload),'sha256').hex(),signature)
            or not compare_digest(hashlib.sha256(evidence).hexdigest(), payload['evidence_sha256'])):
        raise ValueError('Prediction or evidence changed after freezing')
    evidence = json.loads(evidence)
    verify_shots(run, evidence)
    return evidence['case']


def verify_shots(run, evidence):
    for shot in evidence['shots']:
        if not re.fullmatch(r'[0-9a-f]{32}\.(?:png|jpg)', shot['file']):
            raise ValueError('Invalid screenshot name')
        if hashlib.sha256((run/shot['file']).read_bytes()).hexdigest() != shot['sha256']:
            raise ValueError('Screenshot does not match the frozen evidence')


def reveal(origin, token, run, key):
    case = verify(run, key)
    events = event_pages(origin, token, case, case['before_through_id'], case['outcome_through_id'])
    write_once(run/'outcome.json', {'events':events})


def validate_case(case):
    start, cut, end = (case[k] for k in ('start_after_id','before_through_id','outcome_through_id'))
    if (type(case['project_id']) is not int or case['project_id'] <= 0
        or not all(type(i) is int for i in (start, cut, end)) or not 0 <= start <= cut < end):
        raise ValueError('Check project and cursor bounds')
    if not all(isinstance(i, str) and re.fullmatch('[0-9a-f]{32}',i) for i in case.get('before_shot_ids',[])):
        raise ValueError('Invalid screenshot ID')


def prepare(origin, token, run, case):
    validate_case(case)
    bound = case['before_through_id']
    events = event_pages(origin, token, case, case['start_after_id'], bound)
    # Undo and later input deletion can change these live status fields after the cut.
    events = [{k:v for k,v in row.items() if k not in ('state','orphaned_at')} for row in events]
    run.mkdir(parents=True,exist_ok=False)
    shots = []
    for identity in case.get('before_shot_ids', []):
        path = f'/api/projects/{case["project_id"]}/shots/{identity}'
        meta = json.loads(fetch(origin, token, path, {}))
        if not meta['plan_edit_id'] or not case['start_after_id'] < meta['plan_edit_id'] <= bound:
            raise ValueError('Screenshot is not bound to a visible before event')
        body = fetch(origin, token, path, {'raw':'true'})
        suffix = '.png' if meta['content_type']=='image/png' else '.jpg'
        name = f'{identity}{suffix}'
        with (run/name).open('xb') as stream:
            stream.write(body)
        shots.append({'file':name,'event_id':meta['plan_edit_id'],'sha256':hashlib.sha256(body).hexdigest()})
    write_once(run/'evidence.json',{'case':case,'events':events,'shots':shots})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['prepare','freeze','reveal'])
    p.add_argument('run', type=Path)
    p.add_argument('--case', type=Path)
    p.add_argument('--prediction', type=Path)
    args = p.parse_args()
    if args.action == 'prepare':
        if args.case is None:
            p.error('--case is required')
        prepare(endpoint(os.environ['SHADOW_ORIGIN']), os.environ['SHADOW_READ_TOKEN'], args.run, read(args.case))
        return
    key = Path(os.environ['SHADOW_SIGNING_KEY_FILE']).read_bytes()
    if len(key) < 32:
        p.error('The evaluator signing key must have at least 32 bytes')
    if args.action == 'freeze':
        if args.prediction is None:
            p.error('--prediction is required')
        freeze(args.run,args.prediction,key)
        return
    reveal(endpoint(os.environ['SHADOW_ORIGIN']), os.environ['SHADOW_READ_TOKEN'], args.run, key)


if __name__ == '__main__':
    try:
        main()
    except HTTPError as exc:
        raise SystemExit(f'Shadow read failed with HTTP {exc.code}') from None
