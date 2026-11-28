"""Retain a shadow observation per exported route and revision."""

from alembic import op
import sqlalchemy as sa


revision = "0017"
down_revision = "0016"


def upgrade():
    op.create_table(
        "tac_export_observation",
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("project.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("plan_date", sa.Text(), primary_key=True),
        sa.Column("download_version", sa.Integer(), primary_key=True),
        sa.Column("driver_id", sa.Integer(), primary_key=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("final_json", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text()),
    )
    op.create_index("ix_tac_export_observation_plan_date", "tac_export_observation", ["plan_date"])


def downgrade():
    op.drop_index("ix_tac_export_observation_plan_date", table_name="tac_export_observation")
    op.drop_table("tac_export_observation")
