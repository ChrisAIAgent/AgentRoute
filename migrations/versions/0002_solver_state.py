"""ADR-008/009: depot defaults, solution state and integer business minutes."""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('project', sa.Column('depot_lat', sa.Float, nullable=False, server_default='45.40021'))
    op.add_column('project', sa.Column('depot_lng', sa.Float, nullable=False, server_default='-73.51757'))
    op.add_column('project', sa.Column('active_solution_id', sa.Integer))
    op.add_column('solution', sa.Column('unserved', sa.Text, nullable=False, server_default='[]'))
    op.add_column('solution', sa.Column('fingerprint', sa.Text, nullable=False, server_default=''))
    # Convert legacy HH:MM before casting; NULL remains NULL. Migration is the
    # sole schema upgrade path, including for databases produced by stage 1.
    for old in ('arrival_time', 'start_time', 'finish_time'):
        op.execute(sa.text(f"UPDATE step SET {old}=CASE WHEN instr({old}, ':')>0 "
                           f"THEN CAST(substr({old},1,instr({old},':')-1) AS INTEGER)*60+"
                           f"CAST(substr({old},instr({old},':')+1) AS INTEGER) ELSE {old} END"))
    with op.batch_alter_table('step') as batch:
        batch.alter_column('arrival_time', new_column_name='arrival_min', type_=sa.Integer, existing_type=sa.Text, existing_nullable=False)
        batch.alter_column('start_time', new_column_name='start_min', type_=sa.Integer, existing_type=sa.Text)
        batch.alter_column('finish_time', new_column_name='finish_min', type_=sa.Integer, existing_type=sa.Text)


def downgrade():
    with op.batch_alter_table('step') as batch:
        batch.alter_column('arrival_min', new_column_name='arrival_time', type_=sa.Text, existing_type=sa.Integer, existing_nullable=False)
        batch.alter_column('start_min', new_column_name='start_time', type_=sa.Text, existing_type=sa.Integer)
        batch.alter_column('finish_min', new_column_name='finish_time', type_=sa.Text, existing_type=sa.Integer)
    for name in ('arrival_time','start_time','finish_time'):
        op.execute(sa.text(f"UPDATE step SET {name}=printf('%02d:%02d',CAST({name} AS INTEGER)/60,CAST({name} AS INTEGER)%60) WHERE {name} IS NOT NULL"))
    for table, names in [('solution',('fingerprint','unserved')),('project',('active_solution_id','depot_lng','depot_lat'))]:
        # SQLite reflection omits unnamed checks during a table rebuild. Preserve
        # the stage-1 distance-unit constraint explicitly when rolling back.
        extra=()
        if table=='project':
            extra=tuple(sa.CheckConstraint(c['sqltext'],name='ck_project_distance_unit')
                        for c in sa.inspect(op.get_bind()).get_check_constraints(table) if c['name'] is None)
        with op.batch_alter_table(table,table_args=extra) as batch:
            for name in names:
                batch.drop_column(name)
