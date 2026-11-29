"""Store confirmed driver start and end addresses and their coordinates."""

from alembic import op
import sqlalchemy as sa

revision = '0020'
down_revision = '0019'


def upgrade():
    op.create_table(
        'driver_address_location',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('city', sa.Text(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('lat', sa.Float(), nullable=False),
        sa.Column('lng', sa.Float(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
    )
    op.create_table(
        'driver_address_alias',
        sa.Column('key', sa.Text(), primary_key=True),
        sa.Column('address', sa.Text(), nullable=False),
        sa.Column('location_id', sa.Integer(),
                  sa.ForeignKey('driver_address_location.id', ondelete='CASCADE'), nullable=False),
    )
    op.create_index('ix_driver_address_alias_location_id', 'driver_address_alias', ['location_id'])


def downgrade():
    op.drop_table('driver_address_alias')
    op.drop_table('driver_address_location')
