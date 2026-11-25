"""M2.5 D1 durable idempotent responses."""
from alembic import op
import sqlalchemy as sa
revision = '0003'
down_revision = '0002'
branch_labels = depends_on = None

def upgrade():
    op.create_table('idempotency_key',
        sa.Column('key',sa.Text,primary_key=True),
        sa.Column('scope',sa.Text,nullable=False),
        sa.Column('request_hash',sa.Text,nullable=False),
        sa.Column('status_code',sa.Integer,nullable=False),
        sa.Column('response_json',sa.Text,nullable=False),
        sa.Column('created_at',sa.Text,nullable=False),
        sa.Column('expires_at',sa.Text,nullable=False))
    op.create_index('ix_idempotency_key_scope','idempotency_key',['scope'])
    op.create_index('ix_idempotency_key_expires_at','idempotency_key',['expires_at'])

def downgrade():
    op.drop_table('idempotency_key')
