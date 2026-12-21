from alembic import op
from sqlalchemy import Boolean, Column, Integer, String, Text, false

revision = "0005_connection_profiles"
down_revision = "0004_startup_effects"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "connection_profiles",
        Column("id", String(36), primary_key=True),
        Column("revision", Integer, nullable=False),
        Column("configuration", Text, nullable=False),
        Column("file_path", Text),
        Column("credential_managed", Boolean, nullable=False, server_default=false()),
    )
