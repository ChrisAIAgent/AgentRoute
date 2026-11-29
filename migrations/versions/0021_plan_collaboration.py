"""Record account-scoped changes to shared plans."""

import sqlalchemy as sa
from alembic import op

revision = '0021'
down_revision = '0020'


def upgrade():
    op.create_table(
        'plan_edit',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('project_id', sa.Integer(), sa.ForeignKey('project.id', ondelete='CASCADE'), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('account', sa.Text(), nullable=False),
        sa.Column('before_solution', sa.Integer(), nullable=False),
        sa.Column('after_solution', sa.Integer(), nullable=False),
        sa.Column('resources', sa.Text(), nullable=False),
        sa.Column('delta', sa.Text()),
        sa.Column('state', sa.Text()),
        sa.Column('transition_version', sa.Integer()),
        sa.UniqueConstraint('project_id', 'version'),
    )


def downgrade():
    op.drop_table('plan_edit')
