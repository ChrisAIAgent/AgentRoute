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
    snapshot = {'project':project,'drivers':[],'visits':[]}
    orders = {}
    departures = {}
    for driver in plan['drivers']:
        snapshot['drivers'].append({k:(float(v) if k in ('start_lat','start_lng') and v else v) for k,v in driver.items() if k != 'steps'})
        orders[driver['id']] = [s['visit_id'] for s in driver['steps'] if s['visit_id'] is not None]
        departures[driver['id']] = driver['steps'][0]['arrival_min']
    snapshot['visits'] = [{**v,'load':v['load'] or 0,'lat':float(v['lat']) if v['lat'] else None,'lng':float(v['lng']) if v['lng'] else None} for v in visits]
    model = recompute(snapshot,orders,departures,[],'fixed-order-model-check')
    measured = {d['id'] for d in plan['drivers'] if all(s['distance_m'] is not None for s in d['steps'])}
    baseline_km = sum(s['distance_m']/1000 for d in plan['drivers'] if d['id'] in measured for s in d['steps'])
    model_km = sum(s['distance_m']/1000 for d in model['drivers'] if d['id'] in measured for s in d['steps'])
    baseline_time = sum(d['steps'][-1]['arrival_min']-d['steps'][0]['arrival_min'] for d in plan['drivers'])
    km_delta = (model_km/baseline_km-1)*100 if baseline_km else 0
    time_delta = (model['metrics']['total_time_min']/baseline_time-1)*100 if baseline_time else 0
    return {'baseline':path.stem,'stops':len(visits),'business_differences':differences,'distance_model_pct':km_delta,
            'duration_model_pct':time_delta,'model_within_tolerance':abs(km_delta)<=15 and abs(time_delta)<=10,
            'baseline_km':baseline_km,'model_km':model_km,'distance_comparable_drivers':len(measured),
            'distance_uncomputed_drivers':len(plan['drivers'])-len(measured),
            'baseline_min':baseline_time,'model_min':model['metrics']['total_time_min']}


def main():
    paths = sorted((ROOT/'Routific导出结果').glob('Routific solution*.csv'))
    results = [compare(path) for path in paths]
    lines = ['# Gate 4 历史基线回归','',
             '业务列：历史数据结构化回放，再经唯一 exporter 输出。算法栏：同一已服务点集、同一车内顺序，以本地距离/调度模型重算；不是独立求解质量证明。',
             '', '|基线|已服务点|业务差异|里程偏差|时长偏差|模型容差|','|---|---:|---:|---:|---:|---|']
    for result in results:
        lines.append(f"|{result['baseline']}|{result['stops']}|{len(result['business_differences'])}|{result['distance_model_pct']:.2f}%|{result['duration_model_pct']:.2f}%|{'PASS' if result['model_within_tolerance'] else 'FAIL'}|")
    lines.extend(['','已排点集保持，因此点数偏差为 0%。空车、depot 行单独由契约门禁校验。',
                  '距离比较仅包含基线已计算距离的车辆；未计算距离的车辆同时从两侧里程排除，不能把空列当零。时长覆盖同一完整点集。',
                  '上述回放不是独立分车结果，不得据此宣称 Agent 已复现历史分单。不同路网/速度模型的算法指标不保证相同。'])
    (ROOT/'docs/Gate-4-基线偏差.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    local = ROOT/'data/acceptance'
    local.mkdir(parents=True,exist_ok=True)
    (local/'gate4-regression.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'pairs':len(results),'business_differences':sum(len(r['business_differences']) for r in results),
                      'model_failures':sum(not r['model_within_tolerance'] for r in results)},ensure_ascii=False))
    return 0 if len(results)>=13 and all(not r['business_differences'] and r['model_within_tolerance'] for r in results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
