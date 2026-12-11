from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from alembic import context
from app.db.migrations import crosses_sqlite_rebuild
from app.db.models import Base

config = context.config
database_url = config.attributes.get("sqlalchemy_url") or config.get_main_option("sqlalchemy.url")


def include_object(object_, name, type_, reflected, compare_to) -> bool:
    # The initial revision owns the virtual table, its shadow tables and triggers.
    return type_ != "table" or not name.startswith("works_fts")


def _reflect_inline_foreign_key_actions(engine):
    # SQLite's dialect gets inline FK columns from PRAGMA but reads actions only
    # from table-level FOREIGN KEY declarations. ALTER ADD COLUMN uses inline DDL.
    original = engine.dialect.get_foreign_keys

    def get_foreign_keys(connection, table_name, schema=None, **kwargs):
        reflected = original(connection, table_name, schema=schema, **kwargs)
        rows = connection.exec_driver_sql(
            'SELECT "from", "table", "to", on_delete, on_update '
            'FROM pragma_foreign_key_list(?, ?)',
            (table_name, schema or "main"),
        )
        actions = {
            (source, target, column): {
                key: value for key, value in (("ondelete", on_delete), ("onupdate", on_update))
                if value != "NO ACTION"
            }
            for source, target, column, on_delete, on_update in rows
        }
        return [
            {**fk, "options": {
                **fk["options"],
                **actions.get((fk["constrained_columns"][0], fk["referred_table"], fk["referred_columns"][0]), {}),
            }}
            if len(fk["constrained_columns"]) == len(fk["referred_columns"]) == 1 else fk
            for fk in reflected
        ]

    engine.dialect.get_foreign_keys = get_foreign_keys


def run_migrations_online() -> None:
    url = make_url(database_url).set(drivername="sqlite")
    engine = create_engine(url, hide_parameters=True)
    _reflect_inline_foreign_key_actions(engine)
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA busy_timeout=5000")
            context.configure(connection=connection)
            migration = context.get_context()
            while True:
                heads = migration.get_current_heads()
                rebuild = crosses_sqlite_rebuild(config, migration, heads)
                connection.commit()
                connection.exec_driver_sql(
                    "PRAGMA foreign_keys=OFF" if rebuild else "PRAGMA foreign_keys=ON"
                )
                if connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() != int(not rebuild):
                    raise RuntimeError("Could not configure SQLite foreign key enforcement")
                connection.commit()
                connection.exec_driver_sql("BEGIN IMMEDIATE")
                if migration.get_current_heads() == heads:
                    break
                connection.rollback()
            try:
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
                    connection.commit()
                    connection.exec_driver_sql("PRAGMA foreign_keys=ON")
                    if connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() != 1:
                        raise RuntimeError("Could not restore SQLite foreign key enforcement")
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
