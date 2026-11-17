from alembic import op
import sqlalchemy as sa
revision='0004'
down_revision='0003'
branch_labels=depends_on=None

def upgrade():
    op.create_table('job',
        sa.Column('id',sa.Text,primary_key=True),
        sa.Column('project_id',sa.Integer,sa.ForeignKey('project.id',ondelete='CASCADE'),nullable=False),
        sa.Column('kind',sa.Text,nullable=False),sa.Column('state',sa.Text,nullable=False),
        sa.Column('phase',sa.Text,nullable=False),sa.Column('done',sa.Integer,nullable=False),
        sa.Column('total',sa.Integer,nullable=False),sa.Column('input_version',sa.Integer,nullable=False),
        sa.Column('result_solution_id',sa.Integer,sa.ForeignKey('solution.id',ondelete='SET NULL')),
        sa.Column('error_json',sa.Text),sa.Column('cancel_requested',sa.Integer,nullable=False),
        sa.Column('created_at',sa.Text,nullable=False),sa.Column('updated_at',sa.Text,nullable=False),
        sa.CheckConstraint("state IN ('queued','running','cancelling','cancelled','succeeded','failed')"))
    op.create_index('uq_job_running_project','job',['project_id'],unique=True,sqlite_where=sa.text("state IN ('running','cancelling')"))
    op.execute('CREATE INDEX ix_job_project_created ON job(project_id, created_at DESC)')

def downgrade():
    op.drop_table('job')
