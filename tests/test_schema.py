def test_schema_matches_actual_routes_and_cli(client):
    response=client.get('/api/schema')
    assert response.status_code==200
    schema=response.json()
    assert schema['version']=='0.2.6'
    assert 'E_IDEMPOTENCY_MISMATCH' in schema['error_codes']
    assert 'E_JOB_INTERRUPTED' in schema['error_codes']
    assert 'E_IMPORT_NOT_READY' in schema['error_codes']
    assert any(e['path']=='/api/projects/{pid}/solve' and e['method']=='POST' for e in schema['endpoints'])
    commands={c['command']:c for c in schema['commands']}
    assert len(commands)==47
    assert all(c['description'] for c in commands.values())
    command=commands['dispatch solve']
    assert command['parameters']['properties']['time_limit']['default']==30
    assert command['parameters']['required']==['project']


def test_schema_describes_agent_tool_arguments(client):
    commands={c['command']:c for c in client.get('/api/schema').json()['commands']}
    project_get=commands['dispatch project get']['arguments']
    assert project_get==[{'name':'id','type':'integer','location':'positional','required':True}]

    optimize=commands['dispatch solution optimize']
    driver=next(a for a in optimize['arguments'] if a['name']=='driver')
    assert driver['location']=='option'
    assert driver['flags']==['--driver']
    assert driver['type']=='array'
    assert driver['items']=={'type':'integer'}
    assert optimize['parameters']['properties']['driver']=={'type':'array','items':{'type':'integer'}}

    planning=commands['dispatch planning patch']
    body=next(a for a in planning['arguments'] if a['name']=='body')
    assert body['content_schema']=={'$ref':'#/components/schemas/PlanningDocumentPatch'}
    moves=commands['dispatch solution move']['parameters']['properties']['moves']
    assert moves['content_schema']=={'type':'array','items':{'$ref':'#/components/schemas/Move'}}


def test_schema_body_references_resolve(client):
    schema=client.get('/api/schema').json()
    def check(value):
        if isinstance(value,dict):
            ref=value.get('$ref')
            if ref and ref.startswith('#/components/schemas/'):
                assert ref.rsplit('/',1)[1] in schema['schemas']
            for item in value.values():check(item)
        elif isinstance(value,list):
            for item in value:check(item)
    check(schema['commands'])
