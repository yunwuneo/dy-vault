from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from sqlalchemy import event, text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

logger = logging.getLogger(__name__)


class DatabaseManager:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path.resolve()
        self._writer_lock = asyncio.Lock()
        self._wal_initialized = False
        url = URL.create("sqlite+aiosqlite", database=str(self.db_path))
        self._engine = create_async_engine(url, hide_parameters=True)
        # Separate read connections keep query_only enabled for their entire lifetime.
        self._reader_engine = create_async_engine(url, hide_parameters=True)
        event.listen(self._engine.sync_engine, "connect", self._configure_connection)
        event.listen(self._reader_engine.sync_engine, "connect", self._configure_reader)
        self._write_session = async_sessionmaker(self._engine, expire_on_commit=False)
        self._read_session = async_sessionmaker(self._reader_engine, expire_on_commit=False)

    @staticmethod
    def _configure_connection(connection, _record) -> None:
        cursor = connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA temp_store=MEMORY")
        finally:
            cursor.close()

    @classmethod
    def _configure_reader(cls, connection, record) -> None:
        cls._configure_connection(connection, record)
        cursor = connection.cursor()
        try:
            cursor.execute("PRAGMA query_only=ON")
        finally:
            cursor.close()

    async def initialize(self) -> None:
        async with self._writer_lock:
            if not self._wal_initialized:
                self.db_path.parent.mkdir(parents=True, exist_ok=True)
                async with self._engine.connect() as connection:
                    mode = (await connection.exec_driver_sql("PRAGMA journal_mode=WAL")).scalar()
                    if mode != "wal":
                        raise RuntimeError("Could not initialize SQLite WAL")
                self._wal_initialized = True

    @asynccontextmanager
    async def read_session(self) -> AsyncIterator[AsyncSession]:
        async with self._read_session() as session:
            # sqlite3's legacy transaction mode does not begin transactions for SELECT.
            await session.execute(text("BEGIN"))
            yield session

    @asynccontextmanager
    async def write_transaction(
        self,
        *,
        after_commit: Callable[[AsyncSession], Awaitable[None]] | None = None,
    ) -> AsyncIterator[AsyncSession]:
        async with self._writer_lock, self._write_session() as session:
            async with session.begin():
                await session.execute(text("BEGIN IMMEDIATE"))
                yield session
            if after_commit is not None:
                # Keep post-commit snapshots ordered with respect to subsequent writes.
                await after_commit(session)

    async def close(self) -> None:
        async with self._writer_lock:
            try:
                await self._reader_engine.dispose()
                if self._wal_initialized:
                    async with self._engine.connect() as connection:
                        await connection.exec_driver_sql("PRAGMA optimize")
                        await connection.commit()
                        row = (
                            await connection.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
                        ).one()
                        if row[0]:
                            logger.warning("SQLite WAL checkpoint encountered an active reader")
            finally:
                await self._engine.dispose()
                self._wal_initialized = False
