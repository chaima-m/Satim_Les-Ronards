"""Repair forecast timestamps when an older schema was stamped as current."""
from alembic import op
import sqlalchemy as sa

revision = "0011_repair_forecast_created_at"
down_revision = "0010_revoke_sessions"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("forecasts")}
    if "created_at" not in columns:
        op.add_column("forecasts", sa.Column("created_at", sa.DateTime(timezone=True), nullable=True))
        columns.add("created_at")

    fallback = "generated_at, forecast_at" if "generated_at" in columns else "forecast_at"
    op.execute(f"UPDATE forecasts SET created_at = COALESCE(created_at, {fallback})")
    op.alter_column("forecasts", "created_at", existing_type=sa.DateTime(timezone=True), nullable=False)


def downgrade():
    op.drop_column("forecasts", "created_at")
