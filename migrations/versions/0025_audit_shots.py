"""Timestamp reviews and attach bounded visual evidence to audit records."""
import sqlalchemy as sa
from alembic import op

revision = '0025'
down_revision = '0024'


def upgrade():
    op.add_column('engine_review', sa.Column('created_at', sa.Text(), nullable=False, server_default=''))
    op.execute("""UPDATE engine_review SET created_at =
        COALESCE(submitted_at, strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now'))""")
    op.create_table(
        'audit_shot',
        sa.Column('id', sa.Text(), primary_key=True),
        sa.Column('project_id', sa.Integer(), sa.ForeignKey('project.id', ondelete='CASCADE'), nullable=False),
        sa.Column('review_id', sa.Text()),
        sa.Column('plan_edit_id', sa.Integer()),
        sa.Column('milestone', sa.Text(), nullable=False),
        sa.Column('slot', sa.Text(), nullable=False),
        sa.Column('content_type', sa.Text(), nullable=False),
        sa.Column('file_path', sa.Text(), nullable=False),
        sa.Column('byte_size', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.Text(), nullable=False),
    )
    op.create_index('ix_audit_shot_project_created', 'audit_shot', ['project_id', 'created_at'])


def downgrade():
    op.drop_table('audit_shot')
    op.drop_column('engine_review', 'created_at')
