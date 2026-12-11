from alembic import op
from sqlalchemy import Boolean, Column, true

revision = "0004_startup_effects"
down_revision = "0003_appearance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "app_settings",
        Column("startup_effects", Boolean, nullable=False, server_default=true()),
    )
