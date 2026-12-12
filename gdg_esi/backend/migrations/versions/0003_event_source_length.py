"""Preserve full event source names from the dataset."""
from alembic import op
import sqlalchemy as sa

revision = "0003_event_source_length"
down_revision = "0002_dataset_integration"
branch_labels = None
depends_on = None

def upgrade():
    op.alter_column("events", "source", existing_type=sa.String(40), type_=sa.String(120), existing_nullable=False)

def downgrade():
    op.alter_column("events", "source", existing_type=sa.String(120), type_=sa.String(40), existing_nullable=False)
