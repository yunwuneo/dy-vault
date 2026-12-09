import sqlite3
from contextlib import closing


def get_sqlite_info() -> dict[str, str | bool]:
    with closing(sqlite3.connect(":memory:")) as connection:
        try:
            connection.execute(
                "CREATE VIRTUAL TABLE fts_probe USING fts5(x, tokenize='trigram case_sensitive 0')"
            )
        except sqlite3.OperationalError:
            trigram = False
        else:
            trigram = True
    return {"version": sqlite3.sqlite_version, "fts5_trigram": trigram}


def assert_sqlite_capabilities() -> None:
    if sqlite3.sqlite_version_info < (3, 34, 0) or not get_sqlite_info()["fts5_trigram"]:
        raise RuntimeError(
            "SQLite >= 3.34.0 with the case-insensitive FTS5 trigram tokenizer is required"
        )
