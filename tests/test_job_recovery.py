import json
from sqlalchemy import select,inspect
from app.models import Job
from app.services.jobs import JobStore


def test_restart_marks_stale_and_job_constraints(client,project):
    with client.app.state.sessions() as db:
        db.add(Job(id='interrupted',project_id=project['id'],kind='solve',state='running',phase='starting',done=0,total=5,input_version=0))
        db.commit()
    recovered=JobStore(client.app.state.sessions)
    try:
        job=recovered.get('interrupted')
        assert job['state']=='failed' and job['stale'] is True
        assert job['error']['code']=='E_JOB_INTERRUPTED'
        assert not hasattr(recovered,'jobs') and not hasattr(recovered,'active')
        inspector=inspect(client.app.state.engine)
        fks=inspector.get_foreign_keys('job')
        assert {f['constrained_columns'][0]:f['options']['ondelete'] for f in fks}=={'project_id':'CASCADE','result_solution_id':'SET NULL'}
        assert any(i['unique'] for i in inspector.get_indexes('job'))
    finally:recovered.close()
