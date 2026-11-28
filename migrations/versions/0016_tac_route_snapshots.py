"""Track the first TAC recommendation and latest exported route per trip."""

from alembic import op
import sqlalchemy as sa


revision = "0016"
down_revision = "0015"


def upgrade():
    op.create_table(
        "tac_route_snapshot",
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("project.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("plan_date", sa.Text(), primary_key=True),
        sa.Column("driver_id", sa.Integer(), primary_key=True),
        sa.Column("initial_json", sa.Text(), nullable=False),
        sa.Column("download_version", sa.Integer()),
        sa.Column("final_json", sa.Text()),
        sa.Column("reason", sa.Text()),
    )


def downgrade():
    op.drop_table("tac_route_snapshot")
