"""Persist one engine review per Solution export."""

from alembic import op
import sqlalchemy as sa

revision = "0018"
down_revision = "0017"


def upgrade():
    op.create_table(
        "engine_review",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("snapshot", sa.Text(), nullable=False),
        sa.Column("submission", sa.Text(), nullable=True),
        sa.Column("submitted_at", sa.Text(), nullable=True),
    )


def downgrade():
    op.drop_table("engine_review")
