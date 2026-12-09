from pathlib import Path

from alembic.config import Config
from sqlalchemy.engine import URL

from alembic import command


def upgrade_database(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    config = Config(Path(__file__).resolve().parents[2] / "alembic.ini")
    url = URL.create("sqlite", database=str(db_path.resolve()))
    config.attributes["sqlalchemy_url"] = url
    command.upgrade(config, "head")
