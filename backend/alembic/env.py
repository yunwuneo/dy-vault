from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from alembic import context
from app.db.models import Base

config = context.config
database_url = config.attributes.get("sqlalchemy_url") or config.get_main_option("sqlalchemy.url")


def include_object(object_, name, type_, reflected, compare_to) -> bool:
    # The initial revision owns the virtual table, its shadow tables and triggers.
    return type_ != "table" or not name.startswith("works_fts")


def run_migrations_online() -> None:
    url = make_url(database_url).set(drivername="sqlite")
    engine = create_engine(url, hide_parameters=True)
    # A future batch revision that recreates a referenced table must be run with this
    # attribute set. SQLite cannot toggle foreign_keys inside an active transaction.
    rebuild = config.attributes.get("sqlite_batch_rebuild", False)
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA busy_timeout=5000")
            connection.exec_driver_sql(
                "PRAGMA foreign_keys=OFF" if rebuild else "PRAGMA foreign_keys=ON"
            )
            connection.commit()
            try:
                connection.exec_driver_sql("BEGIN IMMEDIATE")
                context.configure(
                    connection=connection,
                    target_metadata=Base.metadata,
                    include_object=include_object,
                    render_as_batch=True,
                    transactional_ddl=True,
                )
                with context.begin_transaction():
                    context.run_migrations()
                    if connection.exec_driver_sql("PRAGMA foreign_key_check").first():
                        raise RuntimeError("Migration produced a SQLite foreign key violation")
                connection.commit()
            finally:
                connection.rollback()
                if rebuild:
                    connection.exec_driver_sql("PRAGMA foreign_keys=ON")
                    if connection.exec_driver_sql("PRAGMA foreign_key_check").first():
                        raise RuntimeError("SQLite foreign key check failed after migration")
    finally:
        engine.dispose()


if context.is_offline_mode():
    context.configure(
        url=database_url,
        target_metadata=Base.metadata,
        include_object=include_object,
        literal_binds=True,
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    run_migrations_online()
