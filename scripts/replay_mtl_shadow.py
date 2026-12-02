"""Exercise shadow capture through real API handlers on a temporary database."""
import argparse
from html import escape
import json
from pathlib import Path
import shutil
import tempfile

from fastapi.testclient import TestClient

from app.main import create_app
from app.models import Driver, Visit
from app.services import osrm_endpoint, solution_edits
from app.services.projects import get_project

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / 'Agent Test Runs'
DAY = '2026-11-24'


def ok(response):
    if not response.is_success:
        raise RuntimeError(response.text)
    return response.json()


def seed(client, trip, visits):
    project = ok(client.post('/api/projects', json={
        'name': f'MTL {trip} 影子演练', 'city_code': 'montreal', 'plan_date': DAY,
    }))
    pid = project['id']
    with client.app.state.sessions() as db:
        db.add_all([Driver(project_id=pid, seq=i, name=name, person_key=name, trip_seq=trip,
                           capacity=80, shift_start=660, shift_end=1439, start_address='Candiac')
                    for i, name in enumerate(('MTL-Ugo', 'MTL-Charan'), 1)])
        keys = ('name', 'address', 'lat', 'lng', 'load', 'duration_min', 'tw_start', 'tw_end')
        rows = [Visit(project_id=pid, **{k: visit[k] for k in keys}) for visit in visits]
        db.add_all(rows)
        solution_edits.refresh_import(db, get_project(db, pid), is_visits=True)
        db.commit()
        ids = [row.id for row in rows]
        sid = get_project(db, pid).active_solution_id
    return pid, ok(client.get(f'/api/solutions/{sid}')), ids


def run(client):
    source = json.loads((RUNS / 'DIFF-20261124-BLIND/api-state-initial.json').read_text('utf-8'))
    draft = json.loads((RUNS / 'MTL-SHADOW-20261124-A/shadow-plan.json').read_text('utf-8'))
    planning = json.loads((RUNS / 'QUICK-20261124-A/planning-before.json').read_text('utf-8'))
    originals = {v['name']: v for v in source['A']['visits']['items']}
    known = [originals[g['ids'][0]] for g in draft['groups'] if g['driver'] == 'MTL-Ugo' and len(g['ids']) == 1]
    pending = next(g for g in draft['groups'] if not g['driver'] and len(g['ids']) == 1
                   and originals[g['ids'][0]]['lat'] is not None)
    carry = originals[pending['ids'][0]]
    chosen = known[:3]
    assert len(chosen) == 3
    pid, plan, ids = seed(client, 1, [*chosen, carry])
    region = next(r for r in planning['regions'] if r['driver_name'] == 'MTL-Ugo')
    polygon = [dict(lat=lat, lng=lng) for lng, lat in region['geometry']['coordinates'][0]]
    endpoint = f'/api/projects/{pid}/shadow-observations'
    ok(client.post(endpoint, json={'kind': 'trip_open'}))
    ok(client.post(endpoint, json={'kind': 'selection_preview', 'polygon': polygon, 'selected_ids': ids[:3],
                                   'center': {'lat': 45.45, 'lng': -73.63}, 'zoom': 11, 'basemap': 'mtl',
                                   'solution_id': plan['id'], 'version': plan['project_version']}))

    def move(current, visits, driver_id, position=None):
        return ok(client.patch(f"/api/solutions/{current['id']}/steps",
                               headers={'If-Match': str(current['project_version'])},
                               json={'moves': [{'visit_id': v, 'driver_id': driver_id, 'position': position}
                                               for v in visits], 'optimize': False}))

    drivers = {d['name']: d['id'] for d in plan['drivers']}
    plan = move(plan, ids[:3], drivers['MTL-Ugo'])
    plan = move(plan, ids[:2], drivers['MTL-Charan'])
    plan = move(plan, [ids[1]], drivers['MTL-Charan'], 1)
    order = [s['visit_id'] for d in plan['drivers']
             if d['id'] == drivers['MTL-Charan'] for s in d['steps'] if s['visit_id'] is not None]
    assert order == [ids[1], ids[0]], order
    assert [s['visit_id'] for s in plan['unserved']] == [ids[3]]
    pid2, plan2, _ = seed(client, 2, [carry])
    ok(client.post(f'/api/projects/{pid2}/shadow-observations', json={'kind': 'trip_open'}))
    assert plan2['unserved'][0]['visit']['name'] == carry['name']

    def feed(project):
        url = f'/api/projects/{project}/plan-edits?include=delta'
        page = ok(client.get(url+'&limit=2'))
        rows = page['items']
        while page['has_more']:
            page = ok(client.get(url+f"&limit=2&after_id={page['next_after_id']}"))
            rows.extend(page['items'])
        assert rows == ok(client.get(url))['items']
        return rows

    def card(solution):
        if not solution:
            return None

        def point(step):
            return {**step['visit'], 'id':step['visit_id']}

        return {'version':solution['project_version'],
                'drivers':[{**d,'stops':[point(step) for step in d['steps'] if step['visit_id'] is not None]}
                           for d in solution['drivers']],
                'unassigned':[point(step) for step in solution['unserved']]}

    events = []
    for row in sorted(feed(pid)+feed(pid2),key=lambda x:x['id']):
        payload = row['delta']
        if 'map' in payload:
            data = {'map':payload['map'],'state':card(payload['before']['solution'])}
        else:
            data = {'before':card(payload['before']),'after':card(payload['after'])}
        events.append({'id':row['id'],'kind':row['kind'],'data':data})
    assert [e['kind'] for e in events] == ['trip_open','selection_preview','move','move','move','trip_open']

    return events


def make_review(events):
    labels = ['打开第一车', '圈选预览', '分给 Ugo', '31 箱改派到 Charan',
              'Charan 手动调序', '打开第二车并回读留单']
    polygon = events[1]['data']['map']['polygon']
    preview = events[1]['data']['state']
    points = [*polygon, *preview['unassigned']]
    west, east = min(p['lng'] for p in points), max(p['lng'] for p in points)
    south, north = min(p['lat'] for p in points), max(p['lat'] for p in points)

    def xy(p):
        return (25 + 550 * (p['lng'] - west) / (east - west),
                22 + 270 * (north - p['lat']) / (north - south))

    def draw(state, area=(), selected=()):
        def locations(items):
            return ' '.join(f'{x:.1f},{y:.1f}' for x, y in (xy(p) for p in items))

        svg = ['<svg viewBox="0 0 600 320" role="img" aria-label="停点和站序示意">']
        if area:
            svg.append(f'<polygon points="{locations(area)}" fill="#bbe1df" stroke="#08786f" stroke-width="2"/>')
        lines = []
        for i, driver in enumerate(state['drivers']):
            stops = driver['stops']
            color = ('#00746c', '#9e431e')[i % 2]
            if stops:
                svg.append(f'<polyline points="{locations(stops)}" fill="none" stroke="{color}" stroke-width="2"/>')
            for seq, stop in enumerate(stops, 1):
                x, y = xy(stop)
                svg.append(f'<circle cx="{x}" cy="{y}" r="11" fill="{color}"><title>{escape(stop["name"])}</title></circle>'
                           f'<text x="{x}" y="{y+4}" text-anchor="middle" fill="white">{seq}</text>')
            names = ' → '.join(escape(s['name']) for s in stops) or '—'
            lines.append(f'<li>{escape(driver["name"])} · {driver["total_load"]} 箱 · {names}</li>')
        for p in state['unassigned']:
            x, y = xy(p)
            color = '#08786f' if p['id'] in selected else '#657686'
            svg.append(f'<circle cx="{x}" cy="{y}" r="8" fill="{color}"><title>{escape(p["name"])}</title></circle>')
        remaining = '、'.join(escape(p['name']) for p in state['unassigned']) or '—'
        return ''.join(svg) + '</svg><ul>' + ''.join(lines) + f'</ul><p>未分配：{remaining}</p>'

    pages = []
    for event, label in zip(events, labels):
        data = event['data']
        if 'before' in data:
            body = ''.join(f'<article><h3>{heading} · 版本 {data[key]["version"]}</h3>{draw(data[key])}</article>'
                           for key, heading in (('before', '操作前'), ('after', '操作后')))
        else:
            context = data['map']
            image = 'map-trip-2.jpg' if event == events[-1] else 'map-trip-1.jpg'
            body = (f'<article><h3>历史区域底稿</h3><img src="{image}" alt="MTL 历史区域原图"></article>'
                    f'<article><h3>记录的停点与圈线</h3>'
                    f'{draw(data["state"], context["polygon"], context["selected_ids"])}</article>')
        pages.append(f'<details {"open" if event["id"] == 1 else ""}><summary>{event["id"]}. {label}</summary><div class="grid">{body}</div></details>')
    return """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MTL 影子操作回放</title><style>
body{max-width:1200px;margin:2rem auto;padding:0 1rem;background:#eef4f4;color:#123438;font:16px system-ui}
details,article{background:white;border-radius:.5rem;padding:1rem;margin:.8rem 0}
summary{cursor:pointer;font-weight:650}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,330px),1fr));gap:12px}
article{border:1px solid #cfe0df}img,svg{width:100%;background:#f0f6f5}h3{margin-top:0}li{margin:.4rem 0}
</style><h1>MTL 影子操作回放</h1>
<p>2026-11-24 历史停点子集 · 隔离 API 演练。原图为历史区域底稿；圈线、停点和路线连线按审计数据重绘。</p>
<p><a href="timeline.json">查看原始审计日志</a></p>""" + ''.join(pages) + '</html>'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    osrm_endpoint.OSRM_URL = ''
    osrm_endpoint.OSRM_URLS = {}
    with tempfile.TemporaryDirectory(prefix='chris-mtl-shadow-') as temp:
        with TestClient(create_app(f"sqlite:///{(Path(temp) / 'shadow.db').as_posix()}")) as client:
            events = run(client)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / 'timeline.json').write_text(json.dumps(events, ensure_ascii=False, indent=2), 'utf-8')
    source = ROOT / 'Daily Data/司机区域分配图/11.24'
    for index, name in enumerate(('第一车', '第二车'), 1):
        shutil.copyfile(source / f'11.24{name}.jpg', args.output / f'map-trip-{index}.jpg')
    (args.output / 'index.html').write_text(make_review(events), 'utf-8')
    print(f'{len(events)} events verified in {args.output}')


if __name__ == '__main__':
    main()
