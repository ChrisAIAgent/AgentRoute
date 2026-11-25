"""Classify existing driver rows using their project import rule."""
import json
import re

import sqlalchemy as sa
from alembic import op

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('driver', sa.Column('is_placeholder', sa.Integer(), nullable=False, server_default='0'))
    connection = op.get_bind()
    rows = connection.execute(sa.text('SELECT d.id, d.name, p.settings FROM driver d JOIN project p ON p.id=d.project_id')).all()
    for driver_id, name, settings in rows:
        pattern = json.loads(settings).get('placeholder_driver_pattern', '挂单号')
        if pattern and re.search(pattern, name):
            connection.execute(sa.text('UPDATE driver SET is_placeholder=1 WHERE id=:id'), {'id':driver_id})


def downgrade():
    op.drop_column('driver', 'is_placeholder')
