"""job_postings, application_days, interviews

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _user_fk() -> sa.Column:
    return sa.Column(
        "user_id",
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "job_postings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _user_fk(),
        sa.Column("company", sa.Text(), nullable=False),
        sa.Column("position", sa.Text(), nullable=False),
        sa.Column(
            "technologies",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column("modality", sa.Text(), nullable=False),
        sa.Column("location", sa.Text()),
        sa.Column("seniority", sa.Text()),
        sa.Column("salary_min", sa.Numeric()),
        sa.Column("salary_max", sa.Numeric()),
        sa.Column("salary_currency", sa.Text()),
        sa.Column("salary_period", sa.Text()),
        sa.Column("salary_raw", sa.Text()),
        sa.Column("contact_email", sa.Text()),
        sa.Column("url", sa.Text()),
        sa.Column("raw_description", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_job_postings_user_created", "job_postings", ["user_id", sa.text("created_at DESC")]
    )

    op.create_table(
        "application_days",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _user_fk(),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "day", name="uq_application_days_user_day"),
        sa.CheckConstraint("count >= 0", name="ck_application_days_count_nonneg"),
    )

    op.create_table(
        "interviews",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _user_fk(),
        sa.Column("company_name", sa.Text(), nullable=False),
        sa.Column(
            "job_posting_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("job_postings.id", ondelete="SET NULL"),
        ),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("job_url", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_interviews_user_scheduled", "interviews", ["user_id", "scheduled_at"])


def downgrade() -> None:
    op.drop_index("ix_interviews_user_scheduled", table_name="interviews")
    op.drop_table("interviews")
    op.drop_table("application_days")
    op.drop_index("ix_job_postings_user_created", table_name="job_postings")
    op.drop_table("job_postings")
