from alembic import op
from sqlalchemy import Boolean, Column, false

revision = "0002_onboarding"
down_revision = "0001_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "app_settings",
        Column("onboarding_completed", Boolean, nullable=False, server_default=false()),
    )
