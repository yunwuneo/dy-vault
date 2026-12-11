from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext, RevisionStep
from sqlalchemy.engine import URL

from alembic import command

_SQLITE_REBUILDS = frozenset({"0002", "0003", "0004"})


def crosses_sqlite_rebuild(
    config: Config, migration: MigrationContext, current: tuple[str, ...],
) -> bool:
    if config.attributes.get("sqlite_batch_rebuild"):
        return True
    if "destination_rev" not in migration.opts:
        return False
    # Ask Alembic for the actual upgrade/downgrade steps so relative revisions
    # are resolved against this database. Stamp operations have no DDL steps.
    steps = migration.opts["fn"](current, migration)
    return any(
        isinstance(step, RevisionStep) and step.revision.revision in _SQLITE_REBUILDS
        for step in steps
    )


def upgrade_database(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    config = Config(Path(__file__).resolve().parents[2] / "alembic.ini")
    url = URL.create("sqlite", database=str(db_path.resolve()))
    config.attributes["sqlalchemy_url"] = url
    command.upgrade(config, "head")
