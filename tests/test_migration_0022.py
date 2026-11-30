import json

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from app.config import ROOT
from app.db import make_engine


def upgrade(engine, target):
    config = Config(str(ROOT / 'alembic.ini'))
    config.set_main_option('script_location', str(ROOT / 'migrations'))
    with engine.begin() as connection:
        config.attributes['connection'] = connection
        command.upgrade(config, target)


def test_0022_removes_archived_history_and_repoints_active_solution(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'migration-0022.db').as_posix()}")
    upgrade(engine, '0021')
    with engine.begin() as connection:
        assert connection.execute(text('PRAGMA foreign_keys')).scalar() == 1
        connection.execute(text(
            "INSERT INTO project (id,name,plan_date,timezone,distance_unit,export_prefix,options,settings,"
            "version,depot_lat,depot_lng,active_solution_id,created_at,updated_at) "
            "VALUES (1,'migration','2026-11-17','America/Toronto','km','Routific','{}','{}',2,45.4,-73.5,1,'t','t')"))
        for driver_id, archived in ((1, 0), (2, 1)):
            connection.execute(text(
                "INSERT INTO driver (id,project_id,seq,name,person_key,trip_seq,capacity,shift_start,shift_end,"
                "start_address,locked,breaks,dispatch_status,is_placeholder,archived) "
                "VALUES (:id,1,:seq,:name,:name,1,10,480,1200,'depot',0,'[]','WAITING_FOR_DISPATCH',0,:archived)"),
                {'id': driver_id, 'seq': driver_id, 'name': f'D{driver_id}', 'archived': archived})
        for visit_id, archived in ((1, 0), (2, 1)):
            connection.execute(text(
                "INSERT INTO visit (id,project_id,name,address,duration_min,load,custom_notes,geocode_state,archived) "
                "VALUES (:id,1,:name,'address',10,0,'{}','manual',:archived)"),
                {'id': visit_id, 'name': f'V{visit_id}', 'archived': archived})
        snapshots = {
            1: {'project': {'id': 1}, 'drivers': [{'id': 1}, {'id': 2}], 'visits': [{'id': 1}, {'id': 2}]},
            2: {'project': {'id': 1}, 'drivers': [{'id': 1}], 'visits': [{'id': 1}]},
        }
        for solution_id, version_no in ((1, 2), (2, 1)):
            connection.execute(text(
                "INSERT INTO solution (id,project_id,version_no,status,solver,metrics,options,unserved,fingerprint,created_at) "
                "VALUES (:id,1,:version,'edited','ortools','{}',:options,'[]','','t')"),
                {'id': solution_id, 'version': version_no,
                 'options': json.dumps({'_snapshot': snapshots[solution_id]})})
            connection.execute(text(
                "INSERT INTO step (id,solution_id,driver_id,visit_id,stop_number,seq,arrival_min,idle_min) "
                "VALUES (:id,:solution,1,1,1,1,0,0)"),
                {'id': solution_id, 'solution': solution_id})
        connection.execute(text(
            "INSERT INTO plan_edit (id,project_id,version,account,before_solution,after_solution,resources) "
            "VALUES (1,1,2,'local',2,1,'[]')"))
        connection.execute(text(
            "INSERT INTO engine_review (id,project_id,snapshot) VALUES ('review',1,:snapshot)"),
            {'snapshot': json.dumps({'solution_id': 1, 'routes': [
                {'driver_id': 2, 'exported': {'stops': [{'id': 2}]}}
            ]})})

    upgrade(engine, '0022')

    with engine.connect() as connection:
        assert connection.execute(text('SELECT version_num FROM alembic_version')).scalar() == '0022'
        assert connection.execute(text('SELECT id FROM driver')).scalars().all() == [1]
        assert connection.execute(text('SELECT id FROM visit')).scalars().all() == [1]
        assert connection.execute(text('SELECT id FROM solution')).scalars().all() == [2]
        assert connection.execute(text('SELECT id, solution_id FROM step')).all() == [(2, 2)]
        assert connection.execute(text('SELECT active_solution_id FROM project WHERE id=1')).scalar() == 2
        assert connection.execute(text('SELECT count(*) FROM plan_edit')).scalar() == 0
        assert connection.execute(text('SELECT count(*) FROM engine_review')).scalar() == 0
        assert 'archived' not in {column['name'] for column in inspect(engine).get_columns('driver')}
        assert 'archived' not in {column['name'] for column in inspect(engine).get_columns('visit')}
        assert connection.execute(text('PRAGMA foreign_key_check')).all() == []
