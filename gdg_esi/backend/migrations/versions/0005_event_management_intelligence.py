"""Add event validation metadata and rule-based intelligence suggestions."""
from alembic import op
import sqlalchemy as sa

revision = "0005_event_intelligence"
down_revision = "0004_event_validation_actor"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("events", sa.Column("validated_by_user_id", sa.Integer(), nullable=True))
    op.add_column("events", sa.Column("validation_comment", sa.Text(), nullable=True))
    op.add_column("events", sa.Column("source_reference", sa.String(length=200), nullable=True))
    op.add_column("events", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key("fk_events_validator_user", "events", "users", ["validated_by_user_id"], ["id"])
    op.execute("UPDATE events SET updated_at = created_at WHERE updated_at IS NULL")
    op.alter_column("events", "updated_at", nullable=False)

    op.create_table(
        "ai_event_suggestions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bank_id", sa.Integer(), nullable=True),
        sa.Column("suggested_title", sa.String(length=200), nullable=False),
        sa.Column("category", sa.String(length=60), nullable=False, server_default="transaction_peak_watch"),
        sa.Column("suggested_description", sa.Text(), nullable=False, server_default=""),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("channels", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("estimated_impact", sa.String(length=20), nullable=False, server_default="low"),
        sa.Column("expected_uplift_pct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0"),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("evidence_source", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="suggested"),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_by", sa.Integer(), nullable=True),
        sa.Column("related_event_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["bank_id"], ["banks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reviewed_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["related_event_id"], ["events.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("fingerprint", name="uq_ai_suggestion_fingerprint"),
        sa.CheckConstraint("status IN ('suggested','accepted','dismissed','converted')", name="ck_ai_suggestion_status"),
    )
    op.create_index("ix_ai_event_suggestions_bank_id", "ai_event_suggestions", ["bank_id"])
    op.create_index("ix_ai_event_suggestions_status", "ai_event_suggestions", ["status"])
    op.create_index("ix_ai_suggestions_bank_status", "ai_event_suggestions", ["bank_id", "status"])


def downgrade():
    op.drop_index("ix_ai_suggestions_bank_status", table_name="ai_event_suggestions")
    op.drop_index("ix_ai_event_suggestions_status", table_name="ai_event_suggestions")
    op.drop_index("ix_ai_event_suggestions_bank_id", table_name="ai_event_suggestions")
    op.drop_table("ai_event_suggestions")
    op.drop_constraint("fk_events_validator_user", "events", type_="foreignkey")
    op.drop_column("events", "updated_at")
    op.drop_column("events", "source_reference")
    op.drop_column("events", "validation_comment")
    op.drop_column("events", "validated_by_user_id")
