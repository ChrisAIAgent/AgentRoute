"""Delete archived inputs and remove the archive columns."""

import json

import sqlalchemy as sa
from alembic import op

revision = '0022'
down_revision = '0021'


def upgrade():
    connection = op.get_bind()
    driver_ids = set(connection.execute(sa.text('SELECT id FROM driver WHERE archived = 1')).scalars())
    visit_ids = set(connection.execute(sa.text('SELECT id FROM visit WHERE archived = 1')).scalars())
    if not driver_ids and not visit_ids:
        op.drop_column('driver', 'archived')
        op.drop_column('visit', 'archived')
        return

    project_ids = set(connection.execute(
        sa.text('SELECT project_id FROM driver WHERE archived = 1')
    ).scalars())
    project_ids.update(connection.execute(
        sa.text('SELECT project_id FROM visit WHERE archived = 1')
    ).scalars())
    removed_solutions = set()
    for solution_id, project_id, options, unserved in connection.execute(sa.text(
        'SELECT id, project_id, options, unserved FROM solution'
    )):
        snapshot = json.loads(options).get('_snapshot', {})
        pending = json.loads(unserved)
        if ({item.get('id') for item in snapshot.get('drivers', [])} & driver_ids
                or {item.get('id') for item in snapshot.get('visits', [])} & visit_ids
                or {item.get('visit_id') for item in pending} & visit_ids):
            removed_solutions.add(solution_id)
            project_ids.add(project_id)

    affected_driver_ids = set(driver_ids)
    for (driver_id,) in connection.execute(sa.text('SELECT DISTINCT driver_id FROM step WHERE visit_id IN (SELECT id FROM visit WHERE archived = 1)')):
        affected_driver_ids.add(driver_id)

    for solution_id in removed_solutions:
        connection.execute(sa.text('DELETE FROM step WHERE solution_id = :id'), {'id': solution_id})
    for project_id in project_ids:
        active = connection.execute(sa.text(
            'SELECT active_solution_id FROM project WHERE id = :id'
        ), {'id': project_id}).scalar()
        if active in removed_solutions:
            replacement = next((solution_id for (solution_id,) in connection.execute(sa.text(
                'SELECT id FROM solution WHERE project_id = :id ORDER BY version_no DESC'
            ), {'id': project_id}) if solution_id not in removed_solutions), None)
            connection.execute(sa.text('UPDATE project SET active_solution_id = :active WHERE id = :id'),
                               {'active': replacement, 'id': project_id})

    for edit_id, before_solution, after_solution in connection.execute(sa.text(
        'SELECT id, before_solution, after_solution FROM plan_edit'
    )):
        if before_solution in removed_solutions or after_solution in removed_solutions:
            connection.execute(sa.text('DELETE FROM plan_edit WHERE id = :id'), {'id': edit_id})

    for review_id, project_id, snapshot in connection.execute(sa.text(
        'SELECT id, project_id, snapshot FROM engine_review'
    )):
        data = json.loads(snapshot)
        routes = data.get('routes', [])
        if (project_id in project_ids and (
                data.get('solution_id') in removed_solutions
                or any(route.get('driver_id') in driver_ids for route in routes)
                or any(stop.get('id') in visit_ids
                       for route in routes
                       for stop in route.get('exported', {}).get('stops', [])))):
            connection.execute(sa.text('DELETE FROM engine_review WHERE id = :id'), {'id': review_id})

    run_ids = set(connection.execute(sa.text(
        'SELECT id FROM tac_run WHERE driver_id IN (SELECT id FROM driver WHERE archived = 1)'
    )).scalars())
    for solution_id in removed_solutions:
        run_ids.update(connection.execute(sa.text('SELECT id FROM tac_run WHERE solution_id = :id'), {'id': solution_id}).scalars())
    for run_id in run_ids:
        connection.execute(sa.text('DELETE FROM tac_route_choice WHERE run_id = :run_id'), {'run_id': run_id})
    for driver_id in affected_driver_ids:
        connection.execute(sa.text('DELETE FROM tac_run WHERE driver_id = :id'), {'id': driver_id})
        connection.execute(sa.text('DELETE FROM tac_route_snapshot WHERE driver_id = :id'), {'id': driver_id})
        connection.execute(sa.text('DELETE FROM tac_export_observation WHERE driver_id = :id'), {'id': driver_id})
    for run_id in run_ids:
        connection.execute(sa.text('DELETE FROM tac_run WHERE id = :id'), {'id': run_id})
    connection.execute(sa.text('DELETE FROM tac_conversation WHERE driver_id IN (SELECT id FROM driver WHERE archived = 1)'))

    for choice_run, project_id, payload in connection.execute(sa.text(
        'SELECT run_id, project_id, payload_json FROM tac_route_choice'
    )):
        data = json.loads(payload)
        saved = data.get('saved') or {}
        if project_id in project_ids and (
                data.get('solution_id') in removed_solutions or saved.get('id') in removed_solutions):
            connection.execute(sa.text('DELETE FROM tac_route_choice WHERE run_id = :run_id'), {'run_id': choice_run})

    for step_id, driver_id, visit_id in connection.execute(sa.text('SELECT id, driver_id, visit_id FROM step')):
        if driver_id in driver_ids or visit_id in visit_ids:
            connection.execute(sa.text('DELETE FROM step WHERE id = :id'), {'id': step_id})
    for solution_id in removed_solutions:
        connection.execute(sa.text('DELETE FROM solution WHERE id = :id'), {'id': solution_id})

    connection.execute(sa.text('DELETE FROM driver WHERE archived = 1'))
    connection.execute(sa.text('DELETE FROM visit WHERE archived = 1'))
    op.drop_column('driver', 'archived')
    op.drop_column('visit', 'archived')


def downgrade():
    op.add_column('driver', sa.Column('archived', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('visit', sa.Column('archived', sa.Integer(), nullable=False, server_default='0'))
