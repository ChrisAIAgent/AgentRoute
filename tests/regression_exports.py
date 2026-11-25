"""Historical contract replay plus fixed-route distance-model comparison.

Replay is intentionally labelled: it does not prove independent optimizer quality.
Run from the workspace with python -m tests.regression_exports if tests is a package,
or python tests/regression_exports.py. No CSV is produced here.
"""
import csv
import io
import json
import sys
from pathlib import Path
from collections import OrderedDict

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.services.exporter import rows_for, encode, CUSTOM_COLUMNS
from app.services.manual_plan import recompute
from app.config import DEFAULT_ROAD_FACTOR

BUSINESS = [0,1,3,4,5,6,7,8,9,10,11,12,16,19,20,21,22,23,24,25,26,27,28,29,30]


def minute(text):
    if not text:
        return None
    clock,_,day = text.partition('+')
    hour,minutes = map(int,clock.split(':'))
    return hour*60+minutes+(int(day)*1440 if day else 0)


def from_baseline(path):
    with path.open(encoding='utf-8-sig',newline='') as source:
        rows = list(csv.DictReader(source))
    grouped = OrderedDict()
    visits = []
    for row in rows:
        grouped.setdefault(row['Driver Name'],[]).append(row)
    drivers = []
    for seq,(name,items) in enumerate(grouped.items(),1):
        start = items[0]
        driver = {'id':seq,'seq':seq,'name':name,'phone':start['Driver Phone'],'person_key':name,
                  'start_address':start['Address'],'start_lat':start['Latitude'],'start_lng':start['Longitude'],
                  'shift_start':minute(start['Arrive at']),'shift_end':minute(items[-1]['Arrive at']),
                  'capacity':0,'steps':[]}
        for index,row in enumerate(items):
            vid = None
            visit = None
            if row['Visit Name']:
                vid = len(visits)+1
                visit = {'id':vid,'name':row['Visit Name'],'location_name':row['Address'],'address':row['Address'],
                         'street':row['Street'],'city':row['City'],'state':row['State'],'zip':row['Zip code'],
                         'lat':row['Latitude'],'lng':row['Longitude'],'tw_start':minute(row['Time window start']),
                         'tw_end':minute(row['Time window end']),'duration_min':int(row['Duration'] or 0),'load':int(row['Load']) if row['Load'] else None,
                         'phone':row['Phone'],'email':row['Email'],'types':row['Types'],'notes':row['Notes'],'notes2':row['Notes 2'],
                         'photo_url':row['Photo Url'],'custom_notes':{key:row[key] for key in CUSTOM_COLUMNS}}
                visits.append(visit)
            driver['steps'].append({'visit_id':vid,'visit':visit,'stop_number':int(row['Stop Number']),
                                    'seq':index,'arrival_min':minute(row['Arrive at']),'start_min':minute(row['Start at']),
                                    'finish_min':minute(row['Finish by']),'idle_min':int(row['Idle time'] or 0),
                                    'load':int(row['Load']) if row['Load'] else None,
                                    'distance_m':float(row['Distance(km)'])*1000 if row['Distance(km)'] else None})
        drivers.append(driver)
    project = {'id':1,'version':0,'name':path.name.split(' - ')[1],'plan_date':path.stem.split(' - ')[-1],
               'depot_lat':45.40021,'depot_lng':-73.51757,'export_prefix':'Routific'}
    summary_path = path.with_name(path.name.replace('Routific solution','Routific summary',1))
    if summary_path.exists():
        with summary_path.open(encoding='utf-8-sig',newline='') as source:
            order = {row['Driver Name']:index for index,row in enumerate(csv.DictReader(source))}
        for driver in drivers:
            driver['seq'] = order[driver['name']]
    return project,{'drivers':drivers,'unserved':[]},visits,rows


def compare(path):
    project,plan,visits,original = from_baseline(path)
    tables = rows_for(project,plan)
    actual = list(csv.DictReader(io.StringIO(encode(tables['solution']).decode('utf-8'))))
    reference = {(r['Driver Name'],r['Visit Name']):r for r in original if r['Visit Name']}
    differences = []
    columns = tables['solution']['columns']
    for row in actual:
        if not row['Visit Name']:
            continue
        expected = reference[(row['Driver Name'],row['Visit Name'])]
        for index in BUSINESS:
            key = columns[index]
            if row[key] != expected[key]:
                differences.append({'driver':row['Driver Name'],'visit':row['Visit Name'],'column':key,'expected':expected[key],'actual':row[key]})
    return {'business_differences':differences, 'baseline':path.stem, **measure(path, project, plan, visits)}


def measure(path, project, plan, visits):
    summary_path = path.with_name(path.name.replace('Routific solution','Routific summary',1))
    if not summary_path.is_file():
        return {'solution_only':True}
    with summary_path.open(encoding='utf-8-sig', newline='') as source:
        summary = {row['Driver Name']:row for row in csv.DictReader(source)}
    # ADR-021: 挂单号 is a regular vehicle; every baseline driver counts toward the business metrics.
    drivers = list(plan['drivers'])
    orders = {d['id']:[s['visit_id'] for s in d['steps'] if s['visit_id'] is not None] for d in drivers}
    assigned = {vid for order in orders.values() for vid in order}
    departures = {d['id']:d['steps'][0]['arrival_min'] for d in drivers}
    inputs = [{**v,'load':v['load'] or 0,'lat':float(v['lat']) if v['lat'] else None,
               'lng':float(v['lng']) if v['lng'] else None} for v in visits if v['id'] in assigned]
    with path.open(encoding='utf-8-sig', newline='') as source:
        endpoints = {r['Driver Name']:(float(r['Latitude']),float(r['Longitude']))
                     for r in csv.DictReader(source) if r['Stop Number']=='999' and r['Latitude'] and r['Longitude']}
    vehicles = []
    for driver in drivers:
        depot = {k:float(driver[k]) if driver[k] else None for k in ('start_lat','start_lng')}
        end = endpoints.get(driver['name'], (depot['start_lat'],depot['start_lng']))
        vehicles.append({**driver,**depot,'end_lat':end[0],'end_lng':end[1]})
    snapshot = {'drivers':vehicles, 'visits':inputs}

    def model(factor):
        snapshot['project'] = {**project,'settings':{'road_factor':factor}}
        result = recompute(snapshot,orders,departures,[],'fixed-order-model-check')
        return result, {d['id']:sum(s['distance_m'] for s in d['steps']) / 1000 for d in result['drivers']}

    _, before = model(1.3)
    result, after = model(DEFAULT_ROAD_FACTOR)
    detail = []
    for driver in drivers:
        name = driver['name']
        steps = driver['steps']
        raw = [s['distance_m'] for s in steps]
        solution_km = sum(x or 0 for x in raw)/1000
        summary_distance = summary[name]['Distance(km)']
        summary_km = float(summary_distance) if summary_distance else None
        # Summary fills missing route subtotals, but the source remains auditable.
        complete = all(x is not None for x in raw) and (solution_km > 0 or not orders[driver['id']])
        reference = solution_km if complete else summary_km
        if orders[driver['id']] and reference == 0:
            reference = None
        detail.append({'driver':name,'solution_km':solution_km,'summary_km':summary_km,
                       'reference_km':reference,'reference_source':'solution' if complete else 'summary',
                       'before_km':before[driver['id']],'after_km':after[driver['id']], 'stops':len(orders[driver['id']])})
    comparable = [d for d in detail if d['reference_km'] is not None]
    km = sum(d['reference_km'] for d in comparable)
    base_time = sum(int(summary[d['name']]['Time(min)']) for d in drivers)
    base_count = sum(int(summary[d['name']]['Number of Stops']) for d in drivers)
    model_count = sum(d['number_of_stops'] for d in result['drivers'])
    model_time = result['metrics']['total_time_min']

    def delta(new, reference):
        return (new/reference-1)*100 if reference else (0 if not new else float('inf'))

    old_km = delta(sum(d['before_km'] for d in comparable), km)
    new_km = delta(sum(d['after_km'] for d in comparable), km)
    time = delta(model_time, base_time)
    count = delta(model_count, base_count)
    return {'stops':model_count, 'reference_stops':base_count, 'distance_before_pct':old_km,
            'distance_model_pct':new_km, 'duration_model_pct':time, 'served_pct':count,
            'model_within_tolerance':abs(new_km)<=20 and abs(time)<=10 and abs(count)<=10,
            'distance_unavailable_drivers':len(detail)-len(comparable), 'drivers':detail}


def collect_pairs(baseline_dir):
    if baseline_dir.is_dir():
        paths = sorted(baseline_dir.glob('Routific solution*.csv'))
        scope = 'full'
    else:
        seen = {}
        directories = [ROOT / 'tests/fixtures/golden', *sorted((ROOT / 'Daily Data/Routific Result').glob('*'))]
        for directory in directories:
            for path in sorted(directory.glob('Routific solution*.csv')):
                seen.setdefault(path.name, path)
        paths = sorted(seen.values())
        scope = 'available'
    pairs = [path for path in paths if path.with_name(path.name.replace('Routific solution', 'Routific summary', 1)).is_file()]
    return pairs, scope


HISTORY = '## 历史实测（修复前占位口径）'
RERUN = '## 修复后重跑（普通车辆口径）'


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-dir', type=Path, default=ROOT/'Routific导出结果')
    parser.add_argument('--commit', default=None, help='受测提交 hash，写入修复后重跑节')
    args = parser.parse_args()
    pairs, scope = collect_pairs(args.baseline_dir)
    if not pairs:
        parser.exit(1, 'No baseline solution/summary pairs found\n')
    results = [compare(path) for path in pairs]
    anomaly = next((row for row in results if '11.07蒙特利尔第一车近线' in row['baseline']), None)
    if scope == 'full' and (anomaly is None or len(results) < 14):
        parser.exit(1, f'Expected all 14 historical pairs including 11.07, found {len(results)}\n')
    label = args.commit or '未注明提交（修复后工作树）'
    lines = ['# Gate 4 历史基线回归', '',
             '逐车固定历史停点和顺序重算。ADR-021：挂单号按普通车辆计入停点、里程、时长与汇总；'
             '仅用户显式配置的其他占位司机才排除。业务字段按原历史行重放后经 exporter 核对。'
             '若 solution 的路线里程未计算或整车为零，用配对 summary 的非零小计。两个文件都缺值时，从两侧里程排除该车。'
             '距离是几何模型估计值，非路网距离。', '',
             f'{RERUN}（受测提交 {label}；基线范围 {"全量 14 对" if scope == "full" else f"本地可用 {len(results)} 对"}）', '',
             '|基线|范围|停点|点数偏差|业务差异|里程 1.3|里程 1.50|时长 1.50|缺距离车辆|判定|',
             '|---|---|---:|---:|---:|---:|---:|---:|---:|---|']
    for row in results:
        name = row['baseline']
        main_pair = '2026-11-16' in name or ('2026-11-17' in name and '第一车近线' not in name)
        status = 'PASS' if row['model_within_tolerance'] and not row['business_differences'] else 'FAIL'
        lines.append(f"|{name}|{'主基线' if main_pair else '扩展'}|{row['stops']}|{row['served_pct']:.2f}%|"
                     f"{len(row['business_differences'])}|{row['distance_before_pct']:.2f}%|{row['distance_model_pct']:.2f}%|"
                     f"{row['duration_model_pct']:.2f}%|{row['distance_unavailable_drivers']}|{status}|")
    lines.extend(['', '### 11.07 第一车近线逐车核对', ''])
    if anomaly is None:
        lines.extend(['11.07 基线文件不在本地，逐车数字保留于下方历史节。历史节中「挂单号1 的 23 点属于余单、从业务指标排除」'
                      '是修复前口径，已被 ADR-021 取代：该 23 站按普通车辆计入。', ''])
    else:
        lines.extend(['5 条已分配路线在 solution 的 Distance 各段均为 0，summary 有可信的非零路线小计。'
                      '旧脚本把这些 0 当成已计算值，导致分母漏掉里程。对照原文件首末 depot 地址与坐标相同，编号连续，'
                      '重放按原顺序且只计一次返仓。挂单号1 的 23 站按普通车辆计入（ADR-021）。', '',
                      '|司机|点数|solution km|summary km|模型 1.3 km|模型 1.50 km|比较来源|',
                      '|---|---:|---:|---:|---:|---:|---|'])
        for driver in anomaly['drivers']:
            lines.append(f"|{driver['driver']}|{driver['stops']}|{driver['solution_km']:.4f}|{driver['summary_km']}|"
                         f"{driver['before_km']:.4f}|{driver['after_km']:.4f}|{driver['reference_source']}|")
    target = ROOT/'docs/Gate-4-基线偏差.md'
    old = target.read_text(encoding='utf-8') if target.exists() else ''
    if HISTORY in old:
        history = old[old.index(HISTORY):].rstrip()
    else:
        history = (HISTORY + '\n\n本节保留修复前原始实测数字与当时口径，不改写；其中「挂单号／余单排除」的结论'
                   '已被 ADR-021 与本次修正取代。\n\n' + old.strip())
    lines.extend(['', history, ''])
    target.write_text('\n'.join(lines), encoding='utf-8')
    local = ROOT/'data/acceptance'
    local.mkdir(parents=True, exist_ok=True)
    (local/'gate4-regression.json').write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')
    failed = [r['baseline'] for r in results if not r['model_within_tolerance'] or r['business_differences']]
    print(json.dumps({'pairs': len(results), 'scope': scope, 'failed': failed}, ensure_ascii=False))
    return 0 if not failed else 1


if __name__ == '__main__':
    raise SystemExit(main())
