"""Persist forecast snapshots and deduplicated notification references."""
from alembic import op
import sqlalchemy as sa

revision = "0015_forecast_notifs"
down_revision = "0014_assistant_conversations"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("forecasts", sa.Column("forecast_origin", sa.DateTime(timezone=True), nullable=True))
    op.add_column("forecasts", sa.Column("baseline_volume", sa.Float(), nullable=True))
    op.add_column("forecasts", sa.Column("threshold_volume", sa.Float(), nullable=True))
    op.add_column("forecasts", sa.Column("alert_probability", sa.Float(), nullable=True))
    op.add_column("forecasts", sa.Column("is_alert", sa.Boolean(), nullable=False, server_default=sa.false()))
    inspector = sa.inspect(op.get_bind())
    constraints = {item["name"] for item in inspector.get_unique_constraints("forecasts")}
    if "uq_forecast_series_time" in constraints:
        op.drop_constraint("uq_forecast_series_time", "forecasts", type_="unique")
    indexes = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes("forecasts")}
    if "uq_forecast_series_time" in indexes:
        op.drop_index("uq_forecast_series_time", table_name="forecasts")
    op.create_unique_constraint(
        "uq_forecast_series_snapshot",
        "forecasts",
        ["bank_id", "forecast_at", "channel", "tx_type", "forecast_origin", "horizon_hours"],
    )
    op.create_index("ix_forecasts_forecast_origin", "forecasts", ["forecast_origin"])
    op.add_column("notifications", sa.Column("dedupe_key", sa.String(length=200), nullable=True))
    op.create_index("uq_notifications_dedupe_key", "notifications", ["dedupe_key"], unique=True)


def downgrade():
    op.drop_index("uq_notifications_dedupe_key", table_name="notifications")
    op.drop_column("notifications", "dedupe_key")
    op.drop_index("ix_forecasts_forecast_origin", table_name="forecasts")
    op.drop_constraint("uq_forecast_series_snapshot", "forecasts", type_="unique")
    op.create_unique_constraint(
        "uq_forecast_series_time",
        "forecasts",
        ["bank_id", "forecast_at", "channel", "tx_type"],
    )
    op.drop_column("forecasts", "is_alert")
    op.drop_column("forecasts", "alert_probability")
    op.drop_column("forecasts", "threshold_volume")
    op.drop_column("forecasts", "baseline_volume")
    op.drop_column("forecasts", "forecast_origin")
