"""Persistent TAC conversations, route runs and ordered task events."""
from alembic import op
import sqlalchemy as sa

revision = '0013'
down_revision = '0012'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'tac_conversation',
        sa.Column('id', sa.Text(), primary_key=True),
        sa.Column('project_id', sa.Integer(), sa.ForeignKey('project.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_key', sa.Text(), nullable=False, server_default='local'),
        sa.Column('driver_id', sa.Integer(), sa.ForeignKey('driver.id', ondelete='SET NULL')),
        sa.Column('created_at', sa.Text(), nullable=False),
        sa.Column('updated_at', sa.Text(), nullable=False),
    )
    op.create_index('ix_tac_conversation_project_id', 'tac_conversation', ['project_id'])
    op.create_table(
        'tac_message',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('conversation_id', sa.Text(), sa.ForeignKey('tac_conversation.id', ondelete='CASCADE'), nullable=False),
        sa.Column('role', sa.Text(), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('metadata_json', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('created_at', sa.Text(), nullable=False),
    )
    op.create_index('ix_tac_message_conversation_id', 'tac_message', ['conversation_id'])
    op.create_table(
        'tac_run',
        sa.Column('id', sa.Text(), primary_key=True),
        sa.Column('project_id', sa.Integer(), sa.ForeignKey('project.id', ondelete='CASCADE'), nullable=False),
        sa.Column('conversation_id', sa.Text(), sa.ForeignKey('tac_conversation.id', ondelete='CASCADE'), nullable=False),
        sa.Column('driver_id', sa.Integer(), sa.ForeignKey('driver.id', ondelete='SET NULL'), nullable=False),
        sa.Column('solution_id', sa.Integer(), sa.ForeignKey('solution.id', ondelete='SET NULL'), nullable=False),
        sa.Column('project_version', sa.Integer(), nullable=False),
        sa.Column('instruction', sa.Text(), nullable=False),
        sa.Column('intent', sa.Text(), nullable=False, server_default='analyze'),
        sa.Column('state', sa.Text(), nullable=False, server_default='queued'),
        sa.Column('phase', sa.Text(), nullable=False, server_default='accepted'),
        sa.Column('model_provider', sa.Text(), nullable=False, server_default=''),
        sa.Column('model_name', sa.Text(), nullable=False, server_default=''),
        sa.Column('model_config_id', sa.Text(), nullable=False, server_default=''),
        sa.Column('knowledge_version', sa.Text(), nullable=False, server_default=''),
        sa.Column('knowledge_hash', sa.Text(), nullable=False, server_default=''),
        sa.Column('candidate_json', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('result_json', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('error_json', sa.Text()),
        sa.Column('takeover_requested', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.Text(), nullable=False),
        sa.Column('updated_at', sa.Text(), nullable=False),
        sa.CheckConstraint("state IN ('queued','running','succeeded','failed','cancelled','taken_over')", name='ck_tac_run_state'),
    )
    op.create_index('ix_tac_run_project_id', 'tac_run', ['project_id'])
    op.create_index('ix_tac_run_conversation_id', 'tac_run', ['conversation_id'])
    op.create_table(
        'tac_event',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('run_id', sa.Text(), sa.ForeignKey('tac_run.id', ondelete='CASCADE'), nullable=False),
        sa.Column('seq', sa.Integer(), nullable=False),
        sa.Column('phase', sa.Text(), nullable=False),
        sa.Column('payload_json', sa.Text(), nullable=False, server_default='{}'),
        sa.Column('created_at', sa.Text(), nullable=False),
        sa.UniqueConstraint('run_id', 'seq'),
    )
    op.create_index('ix_tac_event_run_id', 'tac_event', ['run_id'])


def downgrade():
    op.drop_table('tac_event')
    op.drop_index('ix_tac_run_conversation_id', table_name='tac_run')
    op.drop_index('ix_tac_run_project_id', table_name='tac_run')
    op.drop_table('tac_run')
    op.drop_index('ix_tac_message_conversation_id', table_name='tac_message')
    op.drop_table('tac_message')
    op.drop_index('ix_tac_conversation_project_id', table_name='tac_conversation')
    op.drop_table('tac_conversation')
