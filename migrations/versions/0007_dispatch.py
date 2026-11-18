"""Local dispatch state and server audit timestamp."""
from alembic import op
import sqlalchemy as sa

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('driver', sa.Column('dispatch_status', sa.Text(), nullable=False, server_default='WAITING_FOR_DISPATCH'))
    op.add_column('driver', sa.Column('dispatch_updated_at', sa.Text()))


def downgrade():
    op.drop_column('driver', 'dispatch_updated_at')
    op.drop_column('driver', 'dispatch_status')
