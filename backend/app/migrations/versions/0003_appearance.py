from alembic import op
from sqlalchemy import Column, Text

revision = "0003_appearance"
down_revision = "0002_onboarding"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("app_settings", Column("appearance", Text))
