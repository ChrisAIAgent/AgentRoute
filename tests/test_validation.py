from conftest import preview,commit


def test_three_errors_and_transaction(client,project):
    report=preview(client,project,'errors.csv',b'Name,Address,Duration,FromG,ToG\r\n,addr,10,11:30,21:00\r\nb,addr,0,11:30,21:00\r\nc,addr,10,21:00,11:30\r\n')
    assert {i['row'] for i in report['issues'] if i['level']=='blocker'}=={2,3,4}
    assert commit(client,project,report).status_code==422
    assert client.get(f"/api/projects/{project['id']}").json()['visit_count']==0


def test_patch_visit(client,project):
    report=preview(client,project,'one.csv',b'Name,Address,Duration\r\na,addr,10\r\n')
    assert commit(client,project,report).status_code==200
    vid=client.get(f"/api/projects/{project['id']}/visits").json()['items'][0]['id']
    path=f'/api/visits/{vid}'
    body={'lat':45.5,'lng':-73.5,'tw_start':690,'tw_end':1200,'duration_min':15,'load':20}
    assert client.patch(path,json=body).status_code==428
    assert client.patch(path,json=body,headers={'If-Match':'0'}).status_code==409
    assert client.patch(path,json={'arrival_time':'12:00'},headers={'If-Match':'1'}).status_code==422
    assert client.patch(path,json={'lat':100},headers={'If-Match':'1'}).status_code==422
    assert client.patch(path,json={'tw_start':1300,'tw_end':700},headers={'If-Match':'1'}).status_code==422
    result=client.patch(path,json=body,headers={'If-Match':'1'})
    assert result.status_code==200,result.text
    assert result.json()['version']==2 and result.json()['item']['geocode_state']=='manual'
    assert client.patch(path,json={'duration_min':None},headers={'If-Match':'2'}).status_code==422
    assert client.get(f"/api/projects/{project['id']}/visits?limit=0").status_code==422
