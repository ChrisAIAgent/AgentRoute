"""Allow historical TAC runs to outlive pruned solutions."""
from alembic import op
import sqlalchemy as sa

revision = '0015'
down_revision = '0014'


def upgrade():
    op.execute('CREATE TEMP TABLE saved_tac_event AS SELECT * FROM tac_event')
    with op.batch_alter_table('tac_run', recreate='always') as batch:
        batch.alter_column('solution_id', existing_type=sa.Integer(), nullable=True)
    op.execute('INSERT INTO tac_event SELECT * FROM saved_tac_event WHERE id NOT IN (SELECT id FROM tac_event)')
    op.execute('DROP TABLE saved_tac_event')


def downgrade():
    op.execute('CREATE TEMP TABLE saved_tac_event AS SELECT * FROM tac_event')
    with op.batch_alter_table('tac_run', recreate='always') as batch:
        batch.alter_column('solution_id', existing_type=sa.Integer(), nullable=False)
    op.execute('INSERT INTO tac_event SELECT * FROM saved_tac_event WHERE id NOT IN (SELECT id FROM tac_event)')
    op.execute('DROP TABLE saved_tac_event')
