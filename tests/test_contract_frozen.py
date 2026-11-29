import csv
import io
import re
from copy import deepcopy
from pathlib import Path
import pytest
from sqlalchemy import func, select
from app.models import TacExportObservation, TacRouteSnapshot
from app.services import exporter
from test_solution_moves import seed
from regression_exports import from_baseline,compare

GOLDEN = Path(__file__).parent/'fixtures/golden'

# 契约基线含真实配送数据，不随仓库分发（.gitignore）。缺失时跳过，避免新克隆环境误报。
requires_golden = pytest.mark.skipif(
    not list(GOLDEN.glob('Routific solution*.csv')), reason='本地契约基线缺失，跳过回放')


@requires_golden
def test_columns_encoding_and_business_fields():
    for path in GOLDEN.glob('Routific solution*.csv'):
        project,plan,_,_ = from_baseline(path)
        table = exporter.rows_for(project,plan)['solution']
        expected = next(csv.reader(path.open(encoding='utf-8',newline='')))
        assert table['columns'] == expected
        content = exporter.encode(table)
        assert not content.startswith(b'\xef\xbb\xbf')
        assert b'\r\n' in content and b'\n' not in content.replace(b'\r\n',b'')
        assert len(table['columns']) == 31
        assert compare(path)['business_differences'] == []


def test_rows_order_empty_depots_formulas_and_uncomputed_distance(client,project):
    plan = seed(client,project,2)
    data = exporter.rows_for(project,plan)
    assert len(data['solution']['rows']) == 2+2*6
    assert len(data['summary']['rows']) == 6
    starts = [r[13] for r in data['solution']['rows'] if r[2] == '0']
    assert starts == sorted(starts)
    assert [r[0] for r in data['summary']['rows']] == [d['name'] for d in plan['drivers']]
    for row in data['solution']['rows']:
        if row[2] in ('0','999'):
            assert row[17] == '0' and row[19] == '' and row[14] == ''
    for driver,row in zip(plan['drivers'],data['summary']['rows']):
        assert int(row[1]) == driver['steps'][-1]['arrival_min']-driver['steps'][0]['arrival_min']
        assert float(row[2]) == sum(s['distance_m']/1000 for s in driver['steps'])
        assert int(row[3]) == driver['number_of_stops']
        if not driver['number_of_stops']:
            assert row[1:] == ['0','0','0']
    copy = deepcopy(plan)
    copy['drivers'][0]['steps'][1]['distance_m'] = None
    rows = exporter.rows_for(project,copy)['solution']['rows']
    assert all(row[18] == '' for row in rows if row[0] == copy['drivers'][0]['name'])


def test_filenames_distance_precision_quotes_and_preview(client,project):
    plan = seed(client,project,2)
    plan['drivers'][0]['steps'][1]['distance_m'] = 1234.5678912345
    plan['drivers'][0]['steps'][1]['visit']['notes2'] = 'a,"b"\n换行'
    table = exporter.rows_for(project,plan)['solution']
    row = next(r for r in table['rows'] if r[3])
    assert row[18] == str(1234.5678912345/1000)
    assert list(csv.reader(io.StringIO(exporter.encode(table).decode('utf-8'))))[2][24] == 'a,"b"\n换行'
    assert re.match(r'^Routific solution - .* - 2026-11-17\.csv$',exporter.filename(project,'solution'))
    assert exporter.filename({**project,'name':''},'summary') == 'Routific summary - 2026-11-17.csv'
    preview = client.get(f"/api/projects/{project['id']}/export/preview")
    assert preview.status_code == 200,preview.text
    response = client.get(f"/api/projects/{project['id']}/export/solution")
    actual = list(csv.reader(io.StringIO(response.content.decode('utf-8'))))
    assert actual[1:6] == preview.json()['formats']['solution']['rows']
    assert response.headers['content-disposition'].startswith('attachment;')


def test_export_blocks_broken_structure(client,project):
    plan = seed(client,project)
    plan['drivers'][0]['steps'].pop()
    with pytest.raises(Exception) as error:
        exporter.rows_for(project,plan)
    assert error.value.code == 'E_EXPORT_BLOCKED'


def test_solution_export_does_not_create_agent_observations(client, project):
    seed(client, project, 2)
    url = f"/api/projects/{project['id']}/export"
    preview = client.get(f"{url}/preview").json()
    response = client.get(f"{url}/solution")
    assert response.is_success
    assert response.headers["X-Dispatch-Export-Version"] == str(preview["project_version"])
    assert all(len(row) == 31 for row in csv.reader(io.StringIO(response.text)))
    assert client.get(f"{url}/feedback/{preview['project_version']}").status_code == 404
    with client.app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(TacExportObservation)) == 0
        assert db.scalar(select(func.count()).select_from(TacRouteSnapshot)) == 0
