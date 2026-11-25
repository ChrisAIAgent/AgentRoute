"""Add driver.speed_factor (speed multiplier for travel time, NULL = 100%).

Historical speed_kmh values are left untouched: a stored 52 km/h cannot be proven
to have come from a 130% ratio, so no factor is back-filled.
"""
from alembic import op
import sqlalchemy as sa
revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None

def upgrade():
    op.add_column('driver', sa.Column('speed_factor', sa.Float()))

def downgrade():
    op.drop_column('driver', 'speed_factor')