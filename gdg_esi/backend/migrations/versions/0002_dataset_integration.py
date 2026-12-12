"""Dataset-backed transactions, events, metadata and traceability."""
from alembic import op
import sqlalchemy as sa

revision = "0002_dataset_integration"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("banks", sa.Column("source_id", sa.String(80), nullable=True))
    op.add_column("banks", sa.Column("details", sa.JSON(), nullable=False, server_default=sa.text("'{}'")))
    op.create_unique_constraint("uq_banks_source_id", "banks", ["source_id"])
    op.add_column("users", sa.Column("source_id", sa.String(80), nullable=True))
    op.create_unique_constraint("uq_users_source_id", "users", ["source_id"])
    op.add_column("transactions", sa.Column("approved_count", sa.Integer(), nullable=True))
    op.add_column("transactions", sa.Column("declined_count", sa.Integer(), nullable=True))
    op.add_column("transactions", sa.Column("amount_dzd", sa.Float(), nullable=True))
    op.add_column("transactions", sa.Column("tx_type", sa.String(40), nullable=False, server_default="unknown"))
    op.alter_column("events", "bank_id", existing_type=sa.Integer(), nullable=True)
    op.alter_column("events", "created_by", existing_type=sa.Integer(), nullable=True)
    for name, typ, nullable, default in [
        ("source_id", sa.String(100), True, None), ("visibility", sa.String(40), False, "published"),
        ("scope", sa.String(80), False, "bank"), ("channels", sa.JSON(), False, "[]"),
        ("impact_level", sa.String(40), False, "unknown"), ("validation_status", sa.String(40), False, "proposed"),
        ("source", sa.String(40), False, "declared"), ("confidence", sa.Float(), True, None)]:
        op.add_column("events", sa.Column(name, typ, nullable=nullable, server_default=sa.text(f"'{default}'") if default is not None else None))
    op.create_unique_constraint("uq_events_source_id", "events", ["source_id"])
    op.create_table("audit_records", sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.String(100), unique=True), sa.Column("entity_type", sa.String(80), nullable=False),
        sa.Column("entity_id", sa.String(100), nullable=False), sa.Column("action", sa.String(40), nullable=False),
        sa.Column("actor_user_id", sa.String(100)), sa.Column("action_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("field_changed", sa.String(100)), sa.Column("old_value", sa.Text()), sa.Column("new_value", sa.Text()),
        sa.Column("comment", sa.Text()))
    op.create_table("peak_labels", sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.String(100), unique=True, nullable=False),
        sa.Column("bank_id", sa.Integer(), sa.ForeignKey("banks.id", ondelete="CASCADE"), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False), sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("channel", sa.String(60), nullable=False), sa.Column("label_type", sa.String(80), nullable=False),
        sa.Column("linked_event_id", sa.String(100)))
    op.create_index("ix_peak_labels_bank_id", "peak_labels", ["bank_id"])
    op.create_index("ix_peak_labels_starts_at", "peak_labels", ["starts_at"])
    op.create_table("dataset_missing_observations", sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bank_id", sa.Integer(), sa.ForeignKey("banks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False), sa.Column("channel", sa.String(60), nullable=False),
        sa.Column("tx_type", sa.String(60), nullable=False),
        sa.UniqueConstraint("bank_id", "occurred_at", "channel", "tx_type", name="uq_dataset_missing_series_hour"))
    op.create_index("ix_dataset_missing_observations_bank_id", "dataset_missing_observations", ["bank_id"])
    op.create_index("ix_dataset_missing_observations_occurred_at", "dataset_missing_observations", ["occurred_at"])
    op.create_table("alert_rules", sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bank_id", sa.Integer(), sa.ForeignKey("banks.id", ondelete="CASCADE"), nullable=True),
        sa.Column("name", sa.String(120), nullable=False), sa.Column("threshold_pct", sa.Float(), nullable=False),
        sa.Column("absolute_volume_threshold", sa.Integer()), sa.Column("horizon_hours", sa.Integer(), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False), sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True))
    op.create_index("ix_alert_rules_bank_id", "alert_rules", ["bank_id"])

def downgrade():
    op.drop_table("alert_rules"); op.drop_table("dataset_missing_observations"); op.drop_table("peak_labels"); op.drop_table("audit_records")
    for column in ("source_id", "visibility", "scope", "channels", "impact_level", "validation_status", "source", "confidence"):
        if column == "source_id": op.drop_constraint("uq_events_source_id", "events", type_="unique")
        op.drop_column("events", column)
    op.alter_column("events", "bank_id", existing_type=sa.Integer(), nullable=False)
    op.alter_column("events", "created_by", existing_type=sa.Integer(), nullable=False)
    for column in ("tx_type", "amount_dzd", "declined_count", "approved_count"): op.drop_column("transactions", column)
    op.drop_constraint("uq_users_source_id", "users", type_="unique"); op.drop_column("users", "source_id")
    op.drop_constraint("uq_banks_source_id", "banks", type_="unique"); op.drop_column("banks", "source_id"); op.drop_column("banks", "details")
