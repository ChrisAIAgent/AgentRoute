from datetime import datetime, time

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.validator import minutes
from conftest import ROOT, preview, commit, xlsx


@pytest.mark.parametrize('value', [time(11,30),datetime(2026,11,17,11,30),0.479166,'11:30'])
def test_time_four_forms(value):
    assert minutes(value) == 690


@pytest.mark.parametrize('encoding',['utf-8','utf-8-sig','gbk'])
def test_csv_encodings_and_custom_fields(client,project,encoding):
    source='Name,Address,Duration,Load,Ref,Notes2 Shop,赠品,大小件数量,联系ID,Orders,Payment Type\r\n门店,地址,10,2,ref,内部备注,赠品甲,大2,ID01,001;002,cash\r\n'
    report=preview(client,project,'stops.csv',source.encode(encoding))
    assert report['blockers']==0
    assert commit(client,project,report).status_code==200
    row=client.get(f"/api/projects/{project['id']}/visits").json()['items'][0]
    assert row['notes2']=='内部备注' and row['types']=='ref'
    assert row['custom_notes']=={'赠品':'赠品甲','大小件数量':'大2','联系ID':'ID01','合并订单号':'001;002','支付方式':'cash'}


def test_real_samples(client,project):
    for kind,path,expected in [('drivers','Daily Data/司机上传Excel表/11.17/二车sample-drivers.xlsx',6),('visits','Daily Data/停点Excel表/11.17/11.17蒙特全部停点（23点）.xlsx',150)]:
        report=preview(client,project,ROOT.joinpath(path).name,ROOT.joinpath(path).read_bytes(),kind)
        assert report['done']==expected and report['blockers']==0, report
        current=client.get(f"/api/projects/{project['id']}").json()
        result=commit(client,project,report,current['version'])
        assert result.status_code==200,result.text
    rows=[]
    for offset in (0,50,100):
        response=client.get(f"/api/projects/{project['id']}/visits?limit=50&offset={offset}").json()
        assert response['total']==150
        rows.extend(response['items'])
    assert len({v['id'] for v in rows})==150
    assert len(client.get(f"/api/projects/{project['id']}/drivers").json()['items'])==6
    driver=client.get(f"/api/projects/{project['id']}/drivers").json()['items'][1]
    assert driver['name']=='MTL-Tony-2' and driver['person_key']=='MTL-Tony-2' and driver['trip_seq']==1
    assert client.get(f"/api/projects/{project['id']}/visits?q={rows[0]['name']}").json()['total']==1
    assert rows[0]['custom_notes']['合并订单号']=='999149559;999163456'
    assert rows[0]['tw_start']==690 and rows[0]['tw_end']==1260
    assert next(v for v in rows if v['name']=='999171907')['notes2']=='Lime Griffintown'
    print('\nEXIT: 150 visits / 6 drivers / 0 blockers')


def test_mapping_and_original_line_numbers(client,project):
    content=xlsx([['客户','地址','服务'],['a','address',10],[None,None,None],['b','address',-1]])
    report=preview(client,project,'map.xlsx',content,mapping={'name':'客户','address':'地址','duration_min':'服务'})
    assert report['done']==2
    assert any(i['row']==4 and i['level']=='blocker' for i in report['issues'])
    assert commit(client,project,report).status_code==422
    assert client.get(f"/api/projects/{project['id']}").json()['version']==0


def test_idempotence_scope_and_conflict(client,project):
    report=preview(client,project,'one.csv',b'Name,Address,Duration\r\na,addr,10\r\n')
    assert client.post(f"/api/projects/{project['id']}/imports/commit",json={'import_id':report['import_id']}).status_code==428
    assert commit(client,project,report,8).status_code==409
    other=client.post('/api/projects',json={'name':'other','plan_date':'2026-11-17'}).json()
    assert client.get(f"/api/projects/{other['id']}/imports/{report['import_id']}").status_code==404
    assert commit(client,project,report).status_code==200
    assert commit(client,project,report,1).status_code==409
    assert client.get(f"/api/projects/{project['id']}").json()['visit_count']==1


def test_persistence(tmp_path):
    url=f"sqlite:///{(tmp_path/'persist.db').as_posix()}"
    with TestClient(create_app(url)) as first:
        project=first.post('/api/projects',json={'name':'persist','plan_date':'2026-11-17'}).json()
        report=preview(first,project,'one.csv',b'Name,Address,Duration\r\na,addr,10\r\n')
        assert commit(first,project,report).status_code==200
    with TestClient(create_app(url)) as second:
        assert second.get(f"/api/projects/{project['id']}").json()['visit_count']==1


@pytest.mark.parametrize('first_end,second_start',[('13:00','13:00'),('14:00','13:00'),('01:00','23:30')])
def test_independent_trip_rows(client,project,first_end,second_start):
    first_start='23:00' if first_end=='01:00' else '11:30'
    content=f'Driver Name,Start Address,Shift Start,Shift End,Capacity,Plate\r\nMTL-A,addr,{first_start},{first_end},70,ABC001\r\nMTL-A-2,addr,{second_start},23:59,50,ABC001\r\n'
    report=preview(client,project,'trips.csv',content.encode(),kind='drivers')
    assert report['blockers']==0
    overlap=[i for i in report['issues'] if '班次重叠' in i['message']]
    assert overlap==[]
    assert commit(client,project,report).status_code==200
    trips=client.get(f"/api/projects/{project['id']}/drivers").json()['items']
    assert [d['name'] for d in trips]==['MTL-A','MTL-A-2']
    assert [d['person_key'] for d in trips]==['MTL-A','MTL-A-2']
    assert [d['trip_seq'] for d in trips]==[1,1]
    assert [d['capacity'] for d in trips]==[70,50]
    assert all(d['plate']=='ABC001' for d in trips)


def test_append_independent_trip(client,project):
    head='Driver Name,Start Address,Shift Start,Shift End\r\n'
    first=preview(client,project,'one.csv',(head+'MTL-A,addr,11:30,14:00\r\n').encode(),'drivers')
    assert commit(client,project,first).status_code==200
    second=preview(client,project,'two.csv',(head+'MTL-A-2,addr,13:00,20:00\r\n').encode(),'drivers')
    assert second['warnings']==0
    result=commit(client,project,second,1)
    assert result.status_code==200 and result.json()['warnings']==0


def test_deleted_driver_name_can_be_reimported(client, project):
    head = 'Driver Name,Start Address,Shift Start,Shift End\r\n'
    content = (head + 'MTL-A,depot,11:30,14:00\r\n').encode()
    first = preview(client, project, 'driver.csv', content, 'drivers')
    assert first['blockers'] == 0
    assert commit(client, project, first).status_code == 200
    driver = client.get(f"/api/projects/{project['id']}/drivers").json()['items'][0]
    deleted = client.delete(f"/api/drivers/{driver['id']}", headers={'If-Match': '1'})
    assert deleted.status_code == 200

    second = preview(client, project, 'driver.csv', content, 'drivers')
    assert second['blockers'] == 0, second
    current = client.get(f"/api/projects/{project['id']}").json()
    assert commit(client, project, second, current['version']).status_code == 200
    rows = client.get(f"/api/projects/{project['id']}/drivers").json()['items']
    assert len(rows) == 1 and rows[0]['name'] == 'MTL-A'


@pytest.mark.parametrize('internal,shop,expected',[('Primary','Shop','Primary'),('', 'Shop','Shop'),('','', 'Fallback')])
def test_notes2_alias_priority_and_nonempty_fallback(client,project,internal,shop,expected):
    content=xlsx([['Name','Address','Duration','Notes 2','Notes2 Shop','Internal Notes'],
                  ['a','address',10,'Fallback',shop,internal]])
    report=preview(client,project,'notes.xlsx',content)
    assert report['mapping']['notes2']=='Internal Notes'
    assert commit(client,project,report).status_code==200
    row=client.get(f"/api/projects/{project['id']}/visits").json()['items'][0]
    assert row['notes2']==expected


def test_notes2_explicit_override(client,project):
    content=xlsx([['Name','Address','Duration','Notes2 Shop','Internal Notes'],['a','address',10,'Shop','Primary']])
    report=preview(client,project,'notes.xlsx',content,mapping={'name':'Name','address':'Address','duration_min':'Duration','notes2':'Notes2 Shop'})
    assert commit(client,project,report).status_code==200
    assert client.get(f"/api/projects/{project['id']}/visits").json()['items'][0]['notes2']=='Shop'
