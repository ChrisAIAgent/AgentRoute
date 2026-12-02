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


def test_0023_adds_city_column_without_backfill(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'migration-0023.db').as_posix()}")
    upgrade(engine, '0022')
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO project (id,name,plan_date,timezone,distance_unit,export_prefix,options,settings,"
            "version,created_at,updated_at) "
            "VALUES (1,'legacy','2026-11-17','America/Toronto','km','Routific','{}','{}',0,'t','t')"))
    upgrade(engine, 'head')
    with engine.begin() as connection:
        assert 'city_code' in {column['name'] for column in inspect(connection).get_columns('project')}
        assert connection.execute(text('SELECT city_code FROM project WHERE id = 1')).scalar() is None
