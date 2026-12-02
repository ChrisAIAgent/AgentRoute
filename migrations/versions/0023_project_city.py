"""Add project.city_code.

Legacy projects are not backfilled automatically: the audited Montreal
project ID list is assigned per deployment with
scripts/backfill_project_city.py; every other legacy project stays reset
(NULL) until an operator assigns its city.
"""
import sqlalchemy as sa
from alembic import op

revision = '0023'
down_revision = '0022'


def upgrade():
    op.add_column('project', sa.Column('city_code', sa.Text(), nullable=True))


def downgrade():
    op.drop_column('project', 'city_code')
