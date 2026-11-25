import json

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect,text

from conftest import ROOT


def test_integer_time_migration_preserves_stage1_data(client):
    config=Config(str(ROOT/'alembic.ini'))
    config.set_main_option('script_location',str(ROOT/'migrations'))
    with client.app.state.engine.begin() as connection:
        config.attributes['connection']=connection
        command.downgrade(config,'0001')
        assert any('distance_unit' in c['sqltext'] for c in inspect(connection).get_check_constraints('project'))
        connection.execute(text("INSERT INTO project VALUES (1,'legacy','2026-11-17','America/Toronto','km','Routific','{}',0,'now','now')"))
        connection.execute(text("INSERT INTO driver (id,project_id,seq,name,person_key,capacity,shift_start,shift_end,start_address,locked) VALUES (1,1,1,'driver','driver',100,690,1439,'depot',0)"))
        connection.execute(text("INSERT INTO solution (id,project_id,version_no,status,metrics,options,created_at) VALUES (1,1,1,'draft','{}','{}','now')"))
        connection.execute(text("INSERT INTO step (solution_id,driver_id,stop_number,seq,arrival_time,start_time,finish_time,idle_min) VALUES (1,1,0,0,'11:30','11:35','11:45',5)"))
        command.upgrade(config,'head')
        row=connection.execute(text('SELECT arrival_min,start_min,finish_min,typeof(arrival_min) FROM step')).one()
        assert tuple(row)==(690,695,705,'integer')
        columns={c['name']:str(c['type']) for c in inspect(connection).get_columns('step')}
        assert all(columns[k]=='INTEGER' for k in ('arrival_min','start_min','finish_min'))
        assert not any(k in columns for k in ('arrival_time','start_time','finish_time'))
        project=connection.execute(text('SELECT depot_lat,depot_lng FROM project')).one()
        assert tuple(project)==(45.40021,-73.51757)
        assert connection.execute(text('SELECT unserved FROM solution')).scalar()=='[]'
