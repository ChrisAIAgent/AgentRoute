"""Persist optimization settings and driver constraints."""
from alembic import op
import sqlalchemy as sa
revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None

def upgrade():
    op.add_column('project', sa.Column('settings', sa.Text(), nullable=False, server_default='{}'))
    for column in [sa.Column('breaks', sa.Text(), nullable=False, server_default='[]'),
                   sa.Column('speed_kmh', sa.Float()), sa.Column('end_address', sa.Text()),
                   sa.Column('end_lat', sa.Float()), sa.Column('end_lng', sa.Float())]:
        op.add_column('driver', column)

def downgrade():
    for name in ('end_lng', 'end_lat', 'end_address', 'speed_kmh', 'breaks'):
        op.drop_column('driver', name)
    op.drop_column('project', 'settings')
