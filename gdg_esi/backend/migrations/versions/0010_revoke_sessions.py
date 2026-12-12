"""Add per-user token versions for logout and credential revocation."""
from alembic import op
import sqlalchemy as sa

revision = "0010_revoke_sessions"
down_revision = "0009_bank_activation"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    op.drop_column("users", "token_version")
