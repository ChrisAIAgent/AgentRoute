import pytest
from sqlalchemy.orm import sessionmaker

from app.db import make_engine, migrate
from app.errors import AppError
from app.models import Project
from scripts.backfill_project_city import backfill


def seeded_engine(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'backfill.db').as_posix()}")
    migrate(engine)
    session = sessionmaker(bind=engine)
    with session() as db:
        for pid in (1, 2, 3):
            db.add(Project(id=pid, name=f'P{pid}', plan_date='2026-11-17'))
        db.commit()
    return engine


def city_of(engine, pid):
    session = sessionmaker(bind=engine)
    with session() as db:
        return db.get(Project, pid).city_code


def test_backfill_assigns_only_audited_ids(tmp_path):
    engine = seeded_engine(tmp_path)
    result = backfill(engine, [1, 3], 'montreal')
    assert result == {'city': 'montreal', 'updated': [1, 3], 'missing': []}
    assert city_of(engine, 1) == 'montreal'
    assert city_of(engine, 2) is None
    assert city_of(engine, 3) == 'montreal'


def test_backfill_rejects_unknown_city(tmp_path):
    engine = seeded_engine(tmp_path)
    with pytest.raises(AppError) as info:
        backfill(engine, [1], 'chicago')
    assert info.value.status == 422
    assert city_of(engine, 1) is None


def test_backfill_reports_missing_ids(tmp_path):
    engine = seeded_engine(tmp_path)
    result = backfill(engine, [1, 99], 'montreal')
    assert result['updated'] == [1]
    assert result['missing'] == [99]
