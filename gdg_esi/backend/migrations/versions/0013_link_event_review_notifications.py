"""Link persisted notifications to their event submissions."""
from alembic import op
import sqlalchemy as sa

revision = "0013_event_notifs"
down_revision = "0012_repair_event_governance"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("notifications")}
    if "event_id" not in columns:
        op.add_column("notifications", sa.Column("event_id", sa.Integer(), nullable=True))
        op.create_foreign_key(
            "fk_notifications_event_id_events",
            "notifications",
            "events",
            ["event_id"],
            ["id"],
            ondelete="CASCADE",
        )
        op.create_index("ix_notifications_event_id", "notifications", ["event_id"])


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "event_id" not in {column["name"] for column in inspector.get_columns("notifications")}:
        return
    if "ix_notifications_event_id" in {index["name"] for index in inspector.get_indexes("notifications")}:
        op.drop_index("ix_notifications_event_id", table_name="notifications")
    for foreign_key in inspector.get_foreign_keys("notifications"):
        if foreign_key.get("name") and foreign_key.get("constrained_columns") == ["event_id"]:
            op.drop_constraint(foreign_key["name"], "notifications", type_="foreignkey")
    op.drop_column("notifications", "event_id")
