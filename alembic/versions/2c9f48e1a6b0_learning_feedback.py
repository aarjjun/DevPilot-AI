"""learning feedback

Revision ID: 2c9f48e1a6b0
Revises: 5f7c03002fef
Create Date: 2026-08-04 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "2c9f48e1a6b0"
down_revision: str | None = "5f7c03002fef"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "learned_suggestion_feedback",
        sa.Column("learned_pattern_id", sa.String(), nullable=False),
        sa.Column("repository_id", sa.String(), nullable=True),
        sa.Column("repository_path", sa.String(length=2048), nullable=True),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("confidence_before", sa.Float(), nullable=False),
        sa.Column("confidence_after", sa.Float(), nullable=False),
        sa.Column("feedback_metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.String(), nullable=False),
        sa.CheckConstraint(
            "decision in ('approved', 'rejected')",
            name=op.f("ck_learned_suggestion_feedback_learned_suggestion_feedback_decision"),
        ),
        sa.ForeignKeyConstraint(
            ["learned_pattern_id"],
            ["learned_setup_patterns.id"],
            name=op.f(
                "fk_learned_suggestion_feedback_learned_pattern_id_learned_setup_patterns"
            ),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name=op.f("fk_learned_suggestion_feedback_repository_id_repositories"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_learned_suggestion_feedback")),
    )
    op.create_index(
        "ix_learning_feedback_decision_created",
        "learned_suggestion_feedback",
        ["decision", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_learning_feedback_pattern_created",
        "learned_suggestion_feedback",
        ["learned_pattern_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_learning_feedback_pattern_created",
        table_name="learned_suggestion_feedback",
    )
    op.drop_index(
        "ix_learning_feedback_decision_created",
        table_name="learned_suggestion_feedback",
    )
    op.drop_table("learned_suggestion_feedback")
