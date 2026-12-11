import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from pydantic import ValidationError
from sqlalchemy import (
    URL,
    Boolean,
    Column,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    inspect,
    select,
)
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from app.api.contracts import DEFAULT_APPEARANCE, Appearance, AppSettings, SettingsPatch

settings = Table(
    "app_settings",
    MetaData(),
    Column("id", Integer, primary_key=True),
    Column("theme", String, nullable=False),
    Column("locale", String, nullable=False),
    Column("onboarding_completed", Boolean, nullable=False),
    Column("appearance", Text),
    Column("startup_effects", Boolean, nullable=False),
)


def read_settings(connection: Connection) -> AppSettings:
    row = (
        connection.execute(select(settings).where(settings.c.id == 1)).mappings().one()
    )
    return AppSettings(
        theme=row["theme"],
        locale=row["locale"],
        onboarding_completed=row["onboarding_completed"],
        startup_effects=row["startup_effects"],
        appearance=(
            DEFAULT_APPEARANCE
            if row["appearance"] is None
            else Appearance.model_validate_json(row["appearance"])
        ),
    )


class StorageUnavailable(Exception):
    pass


class SettingsStore:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "queryflow.sqlite3"
        self.ready = False
        self.engine = create_engine(
            URL.create("sqlite+pysqlite", database=str(self.path)),
            poolclass=NullPool,
            connect_args={"timeout": 1.0},
            hide_parameters=True,
        )

    def migrate(self) -> None:
        config = Config()
        config.set_main_option(
            "script_location",
            str(Path(__file__).with_name("migrations")).replace("%", "%%"),
        )
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            scripts = ScriptDirectory.from_config(config)
            with self.engine.connect() as connection:
                # SQLite only rolls schema DDL back inside an explicit transaction.
                connection.exec_driver_sql("BEGIN IMMEDIATE")
                current = MigrationContext.configure(connection).get_current_revision()
                if current != scripts.get_current_head():
                    if current is None:
                        if set(inspect(connection).get_table_names()) - {
                            "alembic_version"
                        }:
                            raise StorageUnavailable("Unmanaged application database")
                    else:
                        scripts.get_revision(current)
                        self._backup()
                    config.attributes["connection"] = connection
                    command.upgrade(config, "head")
                read_settings(connection)
                connection.commit()
        except (
            OSError,
            sqlite3.Error,
            SQLAlchemyError,
            CommandError,
            ValidationError,
        ) as error:
            raise StorageUnavailable(
                "Could not initialize application storage"
            ) from error
        self.ready = True

    def _backup(self) -> None:
        # A separate read connection snapshots committed pages under the migration's
        # write reservation. Publish the backup only after SQLite closes it.
        backup = self.path.with_name(
            f"queryflow-before-migration-{uuid4().hex}.sqlite3"
        )
        partial = backup.with_suffix(".partial")
        with (
            closing(sqlite3.connect(self.path, timeout=1.0)) as source,
            closing(sqlite3.connect(partial, timeout=1.0)) as destination,
        ):
            source.backup(destination)
        partial.rename(backup)

    def access(self, patch: SettingsPatch | None = None) -> AppSettings:
        if not self.ready:
            raise StorageUnavailable("Application storage is unavailable")
        try:
            with self.engine.begin() as connection:
                if patch is not None:
                    changes = patch.model_dump(mode="json", exclude_unset=True)
                    if "appearance" in changes:
                        changes["appearance"] = patch.appearance.model_dump_json()
                    if changes:
                        connection.execute(
                            settings.update().where(settings.c.id == 1).values(changes)
                        )
                return read_settings(connection)
        except (SQLAlchemyError, ValidationError) as error:
            raise StorageUnavailable("Could not access application settings") from error

    def close(self) -> None:
        self.ready = False
        self.engine.dispose()
