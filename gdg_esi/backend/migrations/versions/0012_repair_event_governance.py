"""Restore missing admin tables and persist event-review notifications."""
from alembic import op
import sqlalchemy as sa

revision = "0012_repair_event_governance"
down_revision = "0011_repair_forecast_created_at"
branch_labels = None
depends_on = None


def _tables():
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade():
    tables = _tables()
    if "event_categories" not in tables:
        op.create_table(
            "event_categories",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("name", sa.String(length=60), nullable=False, unique=True),
            sa.Column("label", sa.String(length=120), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_event_categories_name", "event_categories", ["name"], unique=True)

    if "system_settings" not in tables:
        op.create_table(
            "system_settings",
            sa.Column("key", sa.String(length=120), primary_key=True),
            sa.Column("value", sa.JSON(), nullable=False),
            sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )

    if "model_versions" not in tables:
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

    if "forecast_model_metrics" not in tables:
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

    if "notifications" not in tables:
        op.create_table(
            "notifications",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("bank_id", sa.Integer(), sa.ForeignKey("banks.id", ondelete="CASCADE"), nullable=True),
            sa.Column("category", sa.String(length=60), nullable=False),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("resource_type", sa.String(length=80), nullable=True),
            sa.Column("resource_id", sa.String(length=100), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_notifications_user_id", "notifications", ["user_id"])
        op.create_index("ix_notifications_bank_id", "notifications", ["bank_id"])

    op.execute(
        "INSERT INTO event_categories (name, label, active, created_at) "
        "SELECT DISTINCT category, category, TRUE, CURRENT_TIMESTAMP FROM events "
        "WHERE category IS NOT NULL AND trim(category) <> '' "
        "ON CONFLICT (name) DO NOTHING"
    )


def downgrade():
    pass
