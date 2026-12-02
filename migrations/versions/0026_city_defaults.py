"""Store city settings without changing any existing project defaults."""
from alembic import op
import sqlalchemy as sa

revision = '0026'
down_revision = '0025'


def upgrade():
    op.create_table('city_defaults',
                    sa.Column('city_code', sa.Text(), primary_key=True),
                    sa.Column('version', sa.Integer(), nullable=False),
                    sa.Column('payload', sa.Text(), nullable=False))
    op.add_column('project', sa.Column('depot_address', sa.Text()))


def downgrade():
    op.drop_column('project', 'depot_address')
    op.drop_table('city_defaults')
