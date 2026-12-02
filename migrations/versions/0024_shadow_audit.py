"""Extend the existing collaboration journal into the project audit stream."""
import sqlalchemy as sa
from alembic import op

revision = '0024'
down_revision = '0023'

CONVENTION = {'uq': 'uq_%(table_name)s_%(column_0_name)s'}


def upgrade():
    with op.batch_alter_table('plan_edit', naming_convention=CONVENTION,
                              table_kwargs={'sqlite_autoincrement': True}) as batch:
        batch.drop_constraint('uq_plan_edit_project_id', type_='unique')
        batch.alter_column('before_solution', existing_type=sa.Integer(), nullable=True)
        batch.alter_column('after_solution', existing_type=sa.Integer(), nullable=True)
        batch.add_column(sa.Column('created_at', sa.Text(), nullable=False, server_default=''))
        batch.add_column(sa.Column('kind', sa.Text(), nullable=False, server_default='move'))
        batch.add_column(sa.Column('orphaned_at', sa.Text()))
        batch.add_column(sa.Column('journal', sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.create_index('ix_plan_edit_project_id_id', ['project_id', 'id'])
        batch.create_index('ix_plan_edit_project_created', ['project_id', 'created_at'])
    op.execute("""UPDATE plan_edit SET journal = 1,
        state = COALESCE(state, 'noop'),
        created_at = COALESCE(
            (SELECT created_at FROM solution WHERE id = plan_edit.after_solution
              AND project_id = plan_edit.project_id),
            strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now'))""")


def downgrade():
    bind = op.get_bind()
    incompatible = bind.scalar(sa.text("""SELECT count(*) FROM (
      SELECT 1 FROM plan_edit WHERE before_solution IS NULL OR after_solution IS NULL
      UNION ALL
      SELECT 1 FROM plan_edit GROUP BY project_id, version HAVING count(*) > 1
    )"""))
    if incompatible:
        raise RuntimeError('0023 cannot represent this audit history; restore a pre-upgrade backup')
    with op.batch_alter_table('plan_edit') as batch:
        batch.drop_index('ix_plan_edit_project_id_id')
        batch.drop_index('ix_plan_edit_project_created')
        for column in ('created_at', 'kind', 'orphaned_at', 'journal'):
            batch.drop_column(column)
        batch.alter_column('before_solution', existing_type=sa.Integer(), nullable=False)
        batch.alter_column('after_solution', existing_type=sa.Integer(), nullable=False)
        batch.create_unique_constraint('uq_plan_edit_project_id', ['project_id', 'version'])
