"""Original prototype schema. Kept frozen so later migrations remain executable."""
from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    role = sa.Enum("CENTRAL_ADMIN", "BANK_ADMIN", "BANK_USER", name="role")
    op.create_table("banks", sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False, unique=True), sa.Column("code", sa.String(32), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("users", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("email", sa.String(320), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False), sa.Column("full_name", sa.String(160), nullable=False),
        sa.Column("role", role, nullable=False), sa.Column("bank_id", sa.Integer(), sa.ForeignKey("banks.id", ondelete="RESTRICT")),
        sa.Column("active", sa.Boolean(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_users_email", "users", ["email"]); op.create_index("ix_users_bank_id", "users", ["bank_id"])
    op.create_table("transactions", sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bank_id", sa.Integer(), sa.ForeignKey("banks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False), sa.Column("channel", sa.String(60), nullable=False),
        sa.Column("volume", sa.Integer(), nullable=False), sa.Column("source", sa.String(30), nullable=False))
    op.create_index("ix_transactions_bank_id", "transactions", ["bank_id"]); op.create_index("ix_transactions_occurred_at", "transactions", ["occurred_at"])
    op.create_index("ix_transactions_bank_time", "transactions", ["bank_id", "occurred_at"])
    op.create_table("events", sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bank_id", sa.Integer(), sa.ForeignKey("banks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False), sa.Column("description", sa.Text(), nullable=False),
        sa.Column("category", sa.String(60), nullable=False), sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False), sa.Column("expected_uplift_pct", sa.Float(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False), sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_events_bank_id", "events", ["bank_id"]); op.create_index("ix_events_status", "events", ["status"])
    op.create_index("ix_events_bank_start", "events", ["bank_id", "starts_at"])
    op.create_table("forecasts", sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bank_id", sa.Integer(), sa.ForeignKey("banks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("forecast_at", sa.DateTime(timezone=True), nullable=False), sa.Column("predicted_volume", sa.Float(), nullable=False),
        sa.Column("lower_bound", sa.Float(), nullable=False), sa.Column("upper_bound", sa.Float(), nullable=False),
        sa.Column("model_name", sa.String(80), nullable=False), sa.Column("is_demo", sa.Boolean(), nullable=False))
    op.create_index("ix_forecasts_bank_id", "forecasts", ["bank_id"]); op.create_index("ix_forecasts_forecast_at", "forecasts", ["forecast_at"])
    op.create_index("ix_forecasts_bank_time", "forecasts", ["bank_id", "forecast_at"])
    op.create_table("scenarios", sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bank_id", sa.Integer(), sa.ForeignKey("banks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False), sa.Column("name", sa.String(160), nullable=False),
        sa.Column("inputs", sa.JSON(), nullable=False), sa.Column("results", sa.JSON(), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_scenarios_bank_id", "scenarios", ["bank_id"])
    op.create_table("alerts", sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bank_id", sa.Integer(), sa.ForeignKey("banks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(60), nullable=False), sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("title", sa.String(200), nullable=False), sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False), sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_alerts_bank_id", "alerts", ["bank_id"]); op.create_index("ix_alerts_status", "alerts", ["status"])
    op.create_index("ix_alerts_bank_status", "alerts", ["bank_id", "status"])
    op.create_table("anomalies", sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bank_id", sa.Integer(), sa.ForeignKey("banks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False), sa.Column("channel", sa.String(60), nullable=False),
        sa.Column("anomaly_type", sa.String(60), nullable=False), sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False))
    op.create_index("ix_anomalies_bank_id", "anomalies", ["bank_id"]); op.create_index("ix_anomalies_occurred_at", "anomalies", ["occurred_at"])
    op.create_table("infrastructure_metrics", sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bank_id", sa.Integer(), sa.ForeignKey("banks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False), sa.Column("cpu_pct", sa.Float(), nullable=False),
        sa.Column("memory_pct", sa.Float(), nullable=False), sa.Column("network_pct", sa.Float(), nullable=False),
        sa.Column("latency_ms", sa.Float(), nullable=False), sa.Column("capacity_tps", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(30), nullable=False))
    op.create_index("ix_infrastructure_metrics_bank_id", "infrastructure_metrics", ["bank_id"])
    op.create_index("ix_infrastructure_metrics_recorded_at", "infrastructure_metrics", ["recorded_at"])
    op.create_table("model_evaluations", sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bank_id", sa.Integer(), sa.ForeignKey("banks.id", ondelete="CASCADE")),
        sa.Column("model_name", sa.String(100), nullable=False), sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False))
    op.create_index("ix_model_evaluations_bank_id", "model_evaluations", ["bank_id"])

def downgrade():
    for table in ("model_evaluations", "infrastructure_metrics", "anomalies", "alerts", "scenarios", "forecasts", "events", "transactions", "users", "banks"):
        op.drop_table(table)
    sa.Enum(name="role").drop(op.get_bind(), checkfirst=True)
