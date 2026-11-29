"""The only CSV producer. Frozen docs/01 section 7 contract."""
import csv
import io
import json
import re
import zipfile
from sqlalchemy import select
from app.errors import AppError
from app.models import ColumnConfig
from app.services.projects import DEFAULT_COLUMNS, get_project, serialize
from app.services.solutions import read_solution
from app.services.driver_locations import coordinate_ok, driver_locations

SUMMARY_COLUMNS = ['Driver Name', 'Time(min)', 'Distance(km)', 'Number of Stops']
CUSTOM_COLUMNS = ['赠品', '大小件数量', '联系ID', '合并订单号', '支付方式']


def clock(minutes):
    if minutes is None:
        return ''
    return f'{minutes//60:02d}:{minutes%60:02d}'


def value(item):
    return '' if item is None or item == 0 else str(item)


def number(item):
    if item is None:
        return ''
    return '0' if item == 0 else str(item)


def valid_export_point(point):
    # Historical CSV replays pass coordinate strings through verbatim.
    try:
        return coordinate_ok(*(float(value) for value in point))
    except (TypeError, ValueError):
        return False


def filename(project, kind):
    prefix = project.get('export_prefix') or 'Routific'
    name = project.get('name') or ''
    raw = f"{prefix} {kind} - {name+' - ' if name else ''}{project['plan_date']}.csv"
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', raw)


def validate(plan):
    issues = []
    assigned = []
    for driver in plan['drivers']:
        steps = driver['steps']
        customers = [s for s in steps if s['visit_id'] is not None]
        assigned.extend(s['visit_id'] for s in customers)
        expected = [0]+list(range(1,len(customers)+1))+[999]
        if [s['stop_number'] for s in steps] != expected or len(steps) != len(customers)+2:
            issues.append({'driver_id':driver['id'], 'expected_stop_numbers':expected, 'actual':[s['stop_number'] for s in steps]})
        if any(s.get('visit') is None for s in customers):
            issues.append({'driver_id':driver['id'], 'message':'停点业务字段缺失'})
    pending = [u['visit_id'] for u in plan['unserved']]
    if len(assigned) != len(set(assigned)) or set(assigned).intersection(pending):
        issues.append({'message':'停点重复或同时处于未分配集合'})
    if issues:
        raise AppError(422,'E_EXPORT_BLOCKED','导出结构校验失败，请重新打开方案并检查停点',{'differences':issues})


def rows_for(project, plan, columns=None):
    columns = list(DEFAULT_COLUMNS if columns is None else columns)
    if columns != DEFAULT_COLUMNS or len(columns) != 31:
        raise AppError(422,'E_EXPORT_BLOCKED','列配置与冻结的 31 列契约不一致',{'columns':columns})
    validate(plan)
    solution_rows = []
    summary_rows = []
    for driver in sorted(plan['drivers'],key=lambda d:(d['steps'][0]['arrival_min'],d.get('seq',0),d['id'])):
        start, end = driver_locations(driver, project)
        if 'route_start' in driver:
            start = driver['route_start'] or (None, None)
            end = driver['route_end'] or (None, None)
        valid_start, valid_end = valid_export_point(start), valid_export_point(end)
        if any(s['visit_id'] is not None for s in driver['steps']) and (
            driver.get('route_location_stale') or not (valid_start and valid_end)
        ):
            raise AppError(422, 'E_EXPORT_BLOCKED',
                           f"{driver['name']} 的方案起终点缺失或已过期，请在司机页核对坐标并重算",
                           {'driver_id': driver['id']})
        start_address = driver.get('start_address', '')
        end_address = driver.get('end_address')
        if not end_address and driver.get('end_lat') is None and driver.get('end_lng') is None:
            end_address = start_address
        start = start if valid_start else (None, None)
        end = end if valid_end else (None, None)
        computed = all(s['distance_m'] is not None for s in driver['steps'])
        for step in driver['steps']:
            visit = step.get('visit') or {}
            depot = step['visit_id'] is None
            returning = step['stop_number'] == 999
            custom = visit.get('custom_notes') or {}
            lat, lng = end if returning else start
            address = end_address if returning else start_address
            row = [driver['name'],value(driver.get('phone')),str(step['stop_number']),value(visit.get('name')),
                   value(address if depot else visit.get('location_name')),value(visit.get('street')),value(visit.get('city')),
                   value(visit.get('state')),value(visit.get('zip')),value(lat if depot else visit.get('lat')),
                   value(lng if depot else visit.get('lng')),clock(visit.get('tw_start')),clock(visit.get('tw_end')),
                   '' if driver.get('is_placeholder') else clock(step['arrival_min']),'' if depot else clock(step.get('start_min')),'' if depot else clock(step.get('finish_min')),
                   '' if depot else value(visit.get('duration_min')),'0' if depot else number(step.get('idle_min') or 0),
                   number(step['distance_m']/1000) if computed else '', '' if depot else number(visit.get('load')),
                   value(visit.get('phone')),value(visit.get('email')),value(visit.get('types')),value(visit.get('notes')),
                   value(visit.get('notes2') or custom.get('Notes 2')),value(visit.get('photo_url'))]
            row.extend(value(custom.get(key)) for key in CUSTOM_COLUMNS)
            solution_rows.append(row)
    for driver in sorted(plan['drivers'],key=lambda d:(d.get('seq',0),d['id'])):
        steps = driver['steps']
        computed = all(s['distance_m'] is not None for s in steps)
        summary_rows.append([driver['name'],str(steps[-1]['arrival_min']-steps[0]['arrival_min']),
                             number(sum(s['distance_m']/1000 for s in steps)) if computed else '',
                             str(sum(s['visit_id'] is not None for s in steps))])
    assigned = sum(s['visit_id'] is not None for d in plan['drivers'] for s in d['steps'])
    if len(solution_rows) != assigned+2*len(plan['drivers']):
        raise AppError(422,'E_EXPORT_BLOCKED','导出行数不一致',{'expected':assigned+2*len(plan['drivers']),'actual':len(solution_rows)})
    return {'solution':{'columns':columns,'rows':solution_rows},'summary':{'columns':SUMMARY_COLUMNS,'rows':summary_rows}}


def encode(table):
    output = io.StringIO(newline='')
    writer = csv.writer(output,lineterminator='\r\n',quoting=csv.QUOTE_MINIMAL)
    writer.writerow(table['columns'])
    writer.writerows(table['rows'])
    return output.getvalue().encode('utf-8')


def export_data(db, pid):
    project = get_project(db,pid)
    if not project.active_solution_id:
        raise AppError(422,'E_EXPORT_BLOCKED','尚无方案，请先优化')
    columns = list(db.scalars(select(ColumnConfig.label).where(ColumnConfig.project_id==pid,ColumnConfig.enabled==1).order_by(ColumnConfig.seq)))
    plan = read_solution(db,project.active_solution_id)
    data = rows_for(serialize(project),plan,columns)
    return project,plan,data


def preview(db, pid):
    project,plan,data = export_data(db,pid)
    return {'solution_id':plan['id'],'project_id':plan['project_id'],'version_no':plan['version_no'],'project_version':plan['project_version'],'unit':'km / 分钟','formats':{kind:{'filename':filename(serialize(project),kind),
            'columns':table['columns'],'rows':table['rows'][:5],'total':len(table['rows'])} for kind,table in data.items()}}


def download(db, pid, kind, *, prepared=None):
    project,plan,data = prepared if prepared is not None else export_data(db,pid)
    project = serialize(project)
    if kind != 'all':
        return filename(project,kind),encode(data[kind]),'text/csv; charset=utf-8'
    output = io.BytesIO()
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as archive:
        for key,table in data.items():
            archive.writestr(filename(project,key),encode(table))
    return f"{project.get('export_prefix') or 'Routific'} - {project['plan_date']}.zip",output.getvalue(),'application/zip'
