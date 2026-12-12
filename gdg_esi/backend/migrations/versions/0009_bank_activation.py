"""Add bank activation state for account access controls."""
from alembic import op
import sqlalchemy as sa

revision = "0009_bank_activation"
down_revision = "0008_dataset_import_history"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("banks", sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade():
    op.drop_column("banks", "active")
