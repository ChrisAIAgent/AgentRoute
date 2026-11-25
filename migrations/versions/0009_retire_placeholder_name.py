"""ADR-021: 挂单号 drivers become regular vehicles; the retired default pattern is cleared."""
from alembic import op

from app.services.placeholders import retire_legacy_flags

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade():
    retire_legacy_flags(op.get_bind())


def downgrade():
    # Which flags were explicit user config cannot be recovered without guessing; keep the fix.
    pass