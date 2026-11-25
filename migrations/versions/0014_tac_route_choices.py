"""Store dispatcher route choices independently of solution history."""
from alembic import op
import sqlalchemy as sa

revision = '0014'
down_revision = '0013'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'tac_route_choice',
        sa.Column('run_id', sa.Text(), primary_key=True),
        sa.Column('user_key', sa.Text(), nullable=False),
        sa.Column('city', sa.Text(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('payload_json', sa.Text(), nullable=False),
        sa.Column('created_at', sa.Text(), nullable=False),
    )
    op.create_index('ix_tac_route_choice_lookup', 'tac_route_choice', ['user_key', 'city', 'created_at'])


def downgrade():
    op.drop_table('tac_route_choice')
