"""Keep removed drivers available to historical route steps."""
from alembic import op
import sqlalchemy as sa

revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('driver', sa.Column('archived', sa.Integer(), nullable=False, server_default='0'))


def downgrade():
    op.drop_column('driver', 'archived')
