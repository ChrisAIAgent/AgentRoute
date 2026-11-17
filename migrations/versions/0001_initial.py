"""Stage 1 foundation tables."""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    # Freeze this revision: later model edits must use a new migration.
    op.create_table('project',
        sa.Column('id',sa.Integer,primary_key=True), sa.Column('name',sa.Text,nullable=False),
        sa.Column('plan_date',sa.Text,nullable=False), sa.Column('timezone',sa.Text,nullable=False),
        sa.Column('distance_unit',sa.Text,nullable=False), sa.Column('export_prefix',sa.Text,nullable=False),
        sa.Column('options',sa.Text,nullable=False), sa.Column('version',sa.Integer,nullable=False),
        sa.Column('created_at',sa.Text,nullable=False), sa.Column('updated_at',sa.Text,nullable=False),
        sa.CheckConstraint("distance_unit IN ('km','mi')"))
    op.create_table('driver',
        sa.Column('id',sa.Integer,primary_key=True),
        sa.Column('project_id',sa.Integer,sa.ForeignKey('project.id',ondelete='CASCADE'),nullable=False),
        sa.Column('seq',sa.Integer,nullable=False), sa.Column('name',sa.Text,nullable=False),
        sa.Column('phone',sa.Text), sa.Column('person_key',sa.Text,nullable=False),
        sa.Column('trip_seq',sa.Integer,nullable=False,server_default='1'), sa.Column('plate',sa.Text),
        sa.Column('capacity',sa.Integer,nullable=False), sa.Column('types',sa.Text),
        sa.Column('shift_start',sa.Integer,nullable=False), sa.Column('shift_end',sa.Integer,nullable=False),
        sa.Column('start_address',sa.Text,nullable=False), sa.Column('start_lat',sa.Float),
        sa.Column('start_lng',sa.Float), sa.Column('locked',sa.Integer,nullable=False))
    op.create_index('ix_driver_project_id','driver',['project_id'])
    op.create_table('visit',
        sa.Column('id',sa.Integer,primary_key=True),
        sa.Column('project_id',sa.Integer,sa.ForeignKey('project.id',ondelete='CASCADE'),nullable=False),
        sa.Column('name',sa.Text,nullable=False), sa.Column('address',sa.Text), sa.Column('location_name',sa.Text),
        sa.Column('street',sa.Text), sa.Column('city',sa.Text), sa.Column('state',sa.Text), sa.Column('zip',sa.Text),
        sa.Column('lat',sa.Float), sa.Column('lng',sa.Float), sa.Column('tw_start',sa.Integer), sa.Column('tw_end',sa.Integer),
        sa.Column('duration_min',sa.Integer,nullable=False), sa.Column('load',sa.Integer,nullable=False),
        sa.Column('types',sa.Text), sa.Column('notes',sa.Text), sa.Column('notes2',sa.Text),
        sa.Column('phone',sa.Text), sa.Column('email',sa.Text), sa.Column('photo_url',sa.Text),
        sa.Column('custom_notes',sa.Text,nullable=False), sa.Column('geocode_state',sa.Text,nullable=False))
    op.create_index('ix_visit_project_id','visit',['project_id'])
    op.create_table('solution',
        sa.Column('id',sa.Integer,primary_key=True),
        sa.Column('project_id',sa.Integer,sa.ForeignKey('project.id',ondelete='CASCADE'),nullable=False),
        sa.Column('version_no',sa.Integer,nullable=False), sa.Column('status',sa.Text,nullable=False),
        sa.Column('solver',sa.Text), sa.Column('metrics',sa.Text,nullable=False),
        sa.Column('options',sa.Text,nullable=False), sa.Column('created_at',sa.Text,nullable=False))
    op.create_table('step',
        sa.Column('id',sa.Integer,primary_key=True),
        sa.Column('solution_id',sa.Integer,sa.ForeignKey('solution.id',ondelete='CASCADE'),nullable=False),
        sa.Column('driver_id',sa.Integer,sa.ForeignKey('driver.id'),nullable=False),
        sa.Column('visit_id',sa.Integer,sa.ForeignKey('visit.id')),
        sa.Column('stop_number',sa.Integer,nullable=False), sa.Column('seq',sa.Integer,nullable=False),
        sa.Column('arrival_time',sa.Text,nullable=False), sa.Column('start_time',sa.Text), sa.Column('finish_time',sa.Text),
        sa.Column('idle_min',sa.Integer,nullable=False), sa.Column('distance_m',sa.Float), sa.Column('load',sa.Integer))
    op.create_table('column_config',
        sa.Column('id',sa.Integer,primary_key=True),
        sa.Column('project_id',sa.Integer,sa.ForeignKey('project.id',ondelete='CASCADE'),nullable=False),
        sa.Column('kind',sa.Text,nullable=False), sa.Column('key',sa.Text,nullable=False),
        sa.Column('label',sa.Text,nullable=False), sa.Column('seq',sa.Integer,nullable=False),
        sa.Column('enabled',sa.Integer,nullable=False))

def downgrade():
    for table in ('column_config','step','solution','visit','driver','project'):
        op.drop_table(table)
