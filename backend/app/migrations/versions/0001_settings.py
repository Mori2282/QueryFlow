from alembic import op
from sqlalchemy import CheckConstraint, Column, Integer, String

revision = "0001_settings"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "app_settings",
        Column("id", Integer, primary_key=True),
        Column("theme", String, nullable=False),
        Column("locale", String, nullable=False),
        CheckConstraint("id = 1", name="settings_single_row"),
        CheckConstraint("theme IN ('system', 'light', 'dark')", name="settings_theme"),
        CheckConstraint("locale IN ('ru', 'en')", name="settings_locale"),
    )
    op.execute(
        "INSERT INTO app_settings (id, theme, locale) VALUES (1, 'system', 'ru')"
    )
