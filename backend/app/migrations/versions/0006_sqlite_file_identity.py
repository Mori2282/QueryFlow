from alembic import op
from sqlalchemy import Column, Text

revision = "0006_sqlite_file_identity"
down_revision = "0005_connection_profiles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("connection_profiles", Column("file_identity", Text))
