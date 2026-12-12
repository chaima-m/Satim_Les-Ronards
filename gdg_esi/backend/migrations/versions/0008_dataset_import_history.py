"""Track repeatable dataset import runs and their summaries."""
from alembic import op
import sqlalchemy as sa

revision = "0008_dataset_import_history"
down_revision = "0007_anomaly_lifecycle"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("dataset_imports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_id", sa.String(length=36), nullable=False, unique=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("errors", sa.JSON(), nullable=False),
    )
    op.create_index("ix_dataset_imports_status", "dataset_imports", ["status"])
    op.create_index("ix_dataset_imports_started_at", "dataset_imports", ["started_at"])


def downgrade():
    op.drop_index("ix_dataset_imports_started_at", table_name="dataset_imports")
    op.drop_index("ix_dataset_imports_status", table_name="dataset_imports")
    op.drop_table("dataset_imports")
