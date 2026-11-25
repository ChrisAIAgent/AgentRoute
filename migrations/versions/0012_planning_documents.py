"""Independent planning documents for human/Agent region collaboration."""
from alembic import op
import sqlalchemy as sa

revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'planning_document',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('project_id', sa.Integer(), sa.ForeignKey('project.id', ondelete='SET NULL')),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('plan_date', sa.Text()),
        sa.Column('trip', sa.Text(), nullable=False, server_default=''),
        sa.Column('version', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('status', sa.Text(), nullable=False, server_default='draft'),
        sa.Column('created_by', sa.Text(), nullable=False, server_default='human'),
        sa.Column('updated_by', sa.Text(), nullable=False, server_default='human'),
        sa.Column('created_at', sa.Text(), nullable=False),
        sa.Column('updated_at', sa.Text(), nullable=False),
        sa.CheckConstraint("status IN ('draft','confirmed')", name='ck_planning_document_status'),
    )
    op.create_index('ix_planning_document_project_id', 'planning_document', ['project_id'])
    op.create_table(
        'planning_region',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('document_id', sa.Integer(), sa.ForeignKey('planning_document.id', ondelete='CASCADE'), nullable=False),
        sa.Column('driver_id', sa.Integer(), sa.ForeignKey('driver.id', ondelete='SET NULL')),
        sa.Column('route_no', sa.Integer(), nullable=False),
        sa.Column('driver_name', sa.Text(), nullable=False),
        sa.Column('plate', sa.Text(), nullable=False, server_default=''),
        sa.Column('departure', sa.Text(), nullable=False, server_default=''),
        sa.Column('estimated_stop_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('estimated_load', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('geometry', sa.Text(), nullable=False),
        sa.Column('seq', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.Text(), nullable=False),
        sa.Column('updated_at', sa.Text(), nullable=False),
    )
    op.create_index('ix_planning_region_document_id', 'planning_region', ['document_id'])


def downgrade():
    op.drop_table('planning_region')
    op.drop_index('ix_planning_document_project_id', table_name='planning_document')
    op.drop_table('planning_document')
