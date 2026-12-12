"""Preserve declared-event validator metadata."""
from alembic import op
import sqlalchemy as sa

revision = "0004_event_validation_actor"
down_revision = "0003_event_source_length"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("events", sa.Column("validated_by", sa.String(100), nullable=True))
    op.add_column("events", sa.Column("validated_at", sa.DateTime(timezone=True), nullable=True))

def downgrade():
    op.drop_column("events", "validated_at"); op.drop_column("events", "validated_by")
