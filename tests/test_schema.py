def test_schema_matches_actual_routes_and_cli(client):
    response=client.get('/api/schema')
    assert response.status_code==200
    schema=response.json()
    assert schema['version']=='0.2.5'
    assert 'E_IDEMPOTENCY_MISMATCH' in schema['error_codes']
    assert 'E_JOB_INTERRUPTED' in schema['error_codes']
    assert 'E_IMPORT_NOT_READY' in schema['error_codes']
    assert any(e['path']=='/api/projects/{pid}/solve' and e['method']=='POST' for e in schema['endpoints'])
    command=next(c for c in schema['commands'] if c['command']=='dispatch solve')
    assert command['parameters']['properties']['time_limit']['default']==30
    assert command['parameters']['required']==['project']
