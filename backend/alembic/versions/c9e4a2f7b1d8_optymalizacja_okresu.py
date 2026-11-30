"""Optymalizacja okresu jako suma planów idealnych liczona w tle (ZP-155).

Revision ID: c9e4a2f7b1d8
Revises: b4e8d1f6a3c9
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "c9e4a2f7b1d8"
down_revision: Union[str, Sequence[str], None] = "b4e8d1f6a3c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "period_plan_jobs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("file_id", sa.UUID(), nullable=False),
        sa.Column("date_from", sa.Date(), nullable=False),
        sa.Column("date_to", sa.Date(), nullable=False),
        sa.Column("tariff_group", sa.String(length=20), nullable=True),
        sa.Column("tariff_dynamic", sa.Boolean(), nullable=True),
        sa.Column("inputs_key", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("days_total", sa.Integer(), nullable=False),
        sa.Column("days", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("pricing", sa.String(length=200), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('running', 'done', 'failed')", name="ck_period_plan_job_status"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["file_id"], ["energy_data_files.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_period_plan_jobs_lookup", "period_plan_jobs", ["user_id", "file_id", "date_from", "date_to"],
    )


def downgrade() -> None:
    op.drop_index("ix_period_plan_jobs_lookup", table_name="period_plan_jobs")
    op.drop_table("period_plan_jobs")
