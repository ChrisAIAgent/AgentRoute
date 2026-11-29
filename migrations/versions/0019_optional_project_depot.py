"""Allow projects to omit the fallback depot without changing existing coordinates."""

from alembic import op
import sqlalchemy as sa

revision = '0019'
down_revision = '0018'


def _replace_coordinates(*, nullable):
    # Keep the project table itself in place: dropping it would cascade to plans,
    # drivers and visits with SQLite foreign keys enabled.
    # Start the SQLite transaction before altering the schema.
    op.execute('UPDATE project SET depot_lat = depot_lat WHERE 0')
    for axis, old_default in (('lat', '45.40021'), ('lng', '-73.51757')):
        column = f'depot_{axis}'
        old = f'previous_{column}'
        op.execute(f'ALTER TABLE project RENAME COLUMN {column} TO {old}')
        op.add_column('project', sa.Column(column, sa.Float(), nullable=nullable,
                                           server_default=None if nullable else old_default))
        op.execute(f'UPDATE project SET {column} = {old}')
        op.drop_column('project', old)


def upgrade():
    _replace_coordinates(nullable=True)


def downgrade():
    unset = op.get_bind().exec_driver_sql('SELECT 1 FROM project WHERE depot_lat IS NULL OR depot_lng IS NULL LIMIT 1').first()
    if unset:
        raise RuntimeError('Downgrade requires a configured depot in every project.')
    _replace_coordinates(nullable=False)
