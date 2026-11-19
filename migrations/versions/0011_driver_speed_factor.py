"""Add driver.speed_factor (Routific legacy Driving Speed multiplier, NULL = 100%).

Historical speed_kmh values are left untouched: a stored 52 km/h cannot be proven
to have come from a 130% ratio, so no factor is back-filled (docs/18 §4).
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