"""Persist anomaly status and optional event links with duplicate protection."""
from alembic import op
import sqlalchemy as sa

revision = "0007_anomaly_lifecycle"
down_revision = "0006_model_admin_tables"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("anomalies", sa.Column("status", sa.String(length=20), nullable=False, server_default="active"))
    op.add_column("anomalies", sa.Column("related_event_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_anomalies_related_event", "anomalies", "events", ["related_event_id"], ["id"], ondelete="SET NULL")
    op.create_unique_constraint("uq_anomaly_series_time_type", "anomalies", ["bank_id", "occurred_at", "channel", "anomaly_type"])


def downgrade():
    op.drop_constraint("uq_anomaly_series_time_type", "anomalies", type_="unique")
    op.drop_constraint("fk_anomalies_related_event", "anomalies", type_="foreignkey")
    op.drop_column("anomalies", "related_event_id")
    op.drop_column("anomalies", "status")
