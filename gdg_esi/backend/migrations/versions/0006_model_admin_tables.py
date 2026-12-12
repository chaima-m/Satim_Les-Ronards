"""Persist model forecasts, evaluation metrics, model versions, categories/settings."""
from alembic import op
import sqlalchemy as sa

revision = "0006_model_admin_tables"
down_revision = "0005_event_intelligence"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("forecasts", sa.Column("channel", sa.String(length=60), nullable=False, server_default="all"))
    op.add_column("forecasts", sa.Column("tx_type", sa.String(length=40), nullable=False, server_default="all"))
    op.add_column("forecasts", sa.Column("horizon_hours", sa.Integer(), nullable=False, server_default="24"))
    op.add_column("forecasts", sa.Column("created_at", sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE forecasts SET created_at = forecast_at WHERE created_at IS NULL")
    op.alter_column("forecasts", "created_at", nullable=False)
    op.alter_column("forecasts", "model_name", server_default="weekly-seasonal-naive")
    op.alter_column("forecasts", "is_demo", server_default=sa.false())
    op.create_unique_constraint("uq_forecast_series_time", "forecasts",
                                ["bank_id", "forecast_at", "channel", "tx_type"])

    op.create_table(
        "event_categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=60), nullable=False, unique=True),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_event_categories_name", "event_categories", ["name"], unique=True)
    op.create_table(
        "system_settings",
        sa.Column("key", sa.String(length=120), primary_key=True),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "model_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=100), nullable=False, unique=True),
        sa.Column("artifact_path", sa.String(length=500), nullable=False),
        sa.Column("trained_through", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "forecast_model_metrics",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("model_name", sa.String(length=100), nullable=False),
        sa.Column("horizon_hours", sa.Integer(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("model_name", "horizon_hours", name="uq_model_metric_horizon"),
    )
    op.create_index("ix_forecast_model_metrics_model_name", "forecast_model_metrics", ["model_name"])


def downgrade():
    op.drop_index("ix_forecast_model_metrics_model_name", table_name="forecast_model_metrics")
    op.drop_table("forecast_model_metrics")
    op.drop_table("model_versions")
    op.drop_table("system_settings")
    op.drop_index("ix_event_categories_name", table_name="event_categories")
    op.drop_table("event_categories")
    op.drop_constraint("uq_forecast_series_time", "forecasts", type_="unique")
    op.drop_column("forecasts", "created_at")
    op.drop_column("forecasts", "horizon_hours")
    op.drop_column("forecasts", "tx_type")
    op.drop_column("forecasts", "channel")
