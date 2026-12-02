from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, inspect
from fastapi import Request

from app.config import ROOT


def make_engine(url):
    if url.startswith("sqlite:///") and ":memory:" not in url:
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 15})

    @event.listens_for(engine, "connect")
    def configure(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA busy_timeout=15000")

    return engine


def migrate(engine):
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    with engine.begin() as connection:
        tables = set(inspect(connection).get_table_names())
        if tables.intersection({'shadow_event', 'shadow_lesson'}):
            raise RuntimeError('遇到旧影子原型数据库。请保留原件，并从 0023 基线升级验收副本。')
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def get_db(request: Request):
    if getattr(request.state, 'readonly_scope', None):
        from sqlalchemy.orm import Session
        # Own the connection so a mistaken commit cannot return a query_only
        # connection into the pool or bypass the SQLite write guard.
        with request.app.state.engine.connect() as connection:
            connection.exec_driver_sql('PRAGMA query_only=ON')
            try:
                with Session(bind=connection) as session:
                    yield session
            finally:
                connection.rollback()
                connection.exec_driver_sql('PRAGMA query_only=OFF')
        return
    with request.app.state.sessions() as session:
        yield session
