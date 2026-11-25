import threading


def region(route_no=4, driver='MTL-Reda', load=70):
    return {
        'route_no': route_no,
        'driver_name': driver,
        'plate': 'FWE9811',
        'departure': '11:00',
        'estimated_stop_count': 7,
        'estimated_load': load,
        'geometry': {
            'type': 'Polygon',
            'coordinates': [[
                [-73.50, 45.50], [-73.40, 45.50],
                [-73.40, 45.60], [-73.50, 45.60], [-73.50, 45.50],
            ]],
        },
    }


def test_planning_document_crud_and_version_conflict(client):
    created = client.post('/api/planning/documents', json={
        'name': '11.24 第一车映射', 'plan_date': '2026-11-24', 'trip': '第一车', 'regions': [region()],
    })
    assert created.status_code == 201, created.text
    document = created.json()
    assert document['version'] == 0
    assert document['project_id'] is None
    assert document['regions'][0]['geometry']['type'] == 'Polygon'

    listed = client.get('/api/planning/documents').json()
    assert listed['items'][0]['id'] == document['id']

    changed = client.patch(f"/api/planning/documents/{document['id']}",
                           json={'name': '修正后的映射', 'regions': [region(load=80)]},
                           headers={'If-Match': '0'})
    assert changed.status_code == 200, changed.text
    assert changed.json()['version'] == 1
    assert changed.json()['regions'][0]['estimated_load'] == 80

    conflict = client.patch(f"/api/planning/documents/{document['id']}",
                            json={'name': '旧版本覆盖'}, headers={'If-Match': '0'})
    assert conflict.status_code == 409
    assert conflict.json()['code'] == 'E_VERSION_CONFLICT'


def test_planning_agent_preview_apply_and_confirm(client):
    created = client.post('/api/planning/documents', json={
        'name': 'Agent 协同', 'regions': [region()],
    }).json()
    payload = {
        'expected_version': 0,
        'regions': [region(load=90), region(route_no=5, driver='MTL-Mourad', load=60)],
    }
    preview = client.post(f"/api/planning/documents/{created['id']}/agent/preview", json=payload)
    assert preview.status_code == 200, preview.text
    result = preview.json()
    assert result['changes'] == {'added': [5], 'removed': [], 'changed': [4]}
    assert client.get(f"/api/planning/documents/{created['id']}").json()['version'] == 0

    applied = client.post(f"/api/planning/documents/{created['id']}/agent/apply", json=payload,
                          headers={'If-Match': '0'})
    assert applied.status_code == 200, applied.text
    assert applied.json()['version'] == 1
    assert applied.json()['updated_by'] == 'agent'

    confirmed = client.post(f"/api/planning/documents/{created['id']}/confirm",
                            headers={'If-Match': '1'})
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()['status'] == 'confirmed'
    assert confirmed.json()['version'] == 2


def test_planning_validation_and_missing_version(client):
    assert client.post('/api/planning/documents', json={'name': '空规划'}).status_code == 201
    missing = client.patch('/api/planning/documents/1', json={'name': '缺少版本'})
    assert missing.status_code == 428

    duplicate = region()
    invalid = client.post('/api/planning/documents', json={
        'name': '重复路线号', 'regions': [duplicate, duplicate],
    })
    assert invalid.status_code == 422


def test_planning_document_delete_requires_version_and_removes(client):
    created = client.post('/api/planning/documents', json={'name': '待删除规划'}).json()
    document_id = created['id']
    missing = client.delete(f'/api/planning/documents/{document_id}')
    assert missing.status_code == 428
    deleted = client.delete(f'/api/planning/documents/{document_id}', headers={'If-Match': '0'})
    assert deleted.status_code == 204, deleted.text
    assert client.get(f'/api/planning/documents/{document_id}').status_code == 404
    assert all(item['id'] != document_id for item in client.get('/api/planning/documents').json()['items'])


def test_planning_list_sse_pushes_on_create(client):
    connected = threading.Event()
    received = []

    def reader():
        with client.stream('GET', '/api/planning/events') as response:
            assert response.status_code == 200
            for line in response.iter_lines():
                if line.startswith(': connected'):
                    connected.set()
                elif line.startswith('data:'):
                    received.append(line)
                    break

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    assert connected.wait(5)
    response = client.post('/api/planning/documents', json={'name': '列表实时推送'})
    assert response.status_code == 201, response.text
    thread.join(5)
    assert received
    assert 'planning.list.updated' in received[0]
    assert '"action": "created"' in received[0]


def test_planning_sse_pushes_on_agent_apply(client):
    created = client.post('/api/planning/documents', json={
        'name': 'SSE', 'regions': [region()],
    }).json()
    document_id = created['id']
    connected = threading.Event()
    received = []

    def reader():
        with client.stream('GET', f'/api/planning/documents/{document_id}/events') as response:
            assert response.status_code == 200
            for line in response.iter_lines():
                if line.startswith(': connected'):
                    connected.set()
                elif line.startswith('data:'):
                    received.append(line)
                    break

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    assert connected.wait(5)
    response = client.post(f'/api/planning/documents/{document_id}/agent/apply',
                           json={'expected_version': 0, 'regions': [region(load=75)]},
                           headers={'If-Match': '0'})
    assert response.status_code == 200, response.text
    thread.join(5)
    assert received
    assert 'planning.updated' in received[0]
    assert '"actor": "agent"' in received[0]
