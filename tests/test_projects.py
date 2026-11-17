from alembic import command
from alembic.config import Config
from sqlalchemy import select, text, inspect

from app.models import ColumnConfig, Solution
from conftest import ROOT, preview, commit


def test_project_versions_and_defaults(client, project):
    pid = project['id']
    with client.app.state.sessions() as db:
        columns = list(db.scalars(select(ColumnConfig).where(ColumnConfig.project_id == pid).order_by(ColumnConfig.seq)))
        assert len(columns) == 31
        assert [c.label for c in columns][-5:] == ['赠品', '大小件数量', '联系ID', '合并订单号', '支付方式']
        assert db.scalar(text('PRAGMA journal_mode')) == 'wal'
        assert db.scalar(text('PRAGMA foreign_keys')) == 1
    assert client.patch(f'/api/projects/{pid}', json={'name':'changed'}).status_code == 428
    assert client.patch(f'/api/projects/{pid}', json={'name':'changed'}, headers={'If-Match':'1'}).status_code == 409
    assert client.get(f'/api/projects/{pid}').json()['version'] == 0
    assert client.patch(f'/api/projects/{pid}', json={'name':'changed'}, headers={'If-Match':'0'}).json()['version'] == 1
    assert client.delete(f'/api/projects/{pid}', headers={'If-Match':'0'}).status_code == 409
    assert client.delete(f'/api/projects/{pid}', headers={'If-Match':'1'}).status_code == 204
    assert client.get(f'/api/projects/{pid}').status_code == 404


def test_duplicate_and_cascade(client, project):
    report = preview(client, project, 'one.csv', b'Name,Address,Duration,Load\r\na,addr,10,1\r\n')
    assert commit(client, project, report).status_code == 200
    with client.app.state.sessions() as db:
        db.add(Solution(project_id=project['id'], version_no=1, status='draft'))
        db.commit()
    copied = client.post(f"/api/projects/{project['id']}/duplicate", json={'name':'copy'}).json()
    assert copied['version'] == 0 and copied['visit_count'] == 1
    with client.app.state.sessions() as db:
        assert not list(db.scalars(select(Solution).where(Solution.project_id == copied['id'])))
        assert len(list(db.scalars(select(ColumnConfig).where(ColumnConfig.project_id == copied['id'])))) == 31
    assert client.delete(f"/api/projects/{project['id']}", headers={'If-Match':'1'}).status_code == 204
    assert client.get(f"/api/projects/{copied['id']}").json()['visit_count'] == 1


def test_migration_roundtrip(client):
    config = Config(str(ROOT/'alembic.ini'))
    config.set_main_option('script_location', str(ROOT/'migrations'))
    with client.app.state.engine.begin() as connection:
        config.attributes['connection'] = connection
        command.downgrade(config, 'base')
        assert 'visit' not in inspect(connection).get_table_names()
        command.upgrade(config, 'head')
        assert 'visit' in inspect(connection).get_table_names()
