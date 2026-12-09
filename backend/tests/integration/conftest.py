import pytest

from app.db.migrations import upgrade_database
from app.db.session import DatabaseManager
from app.repositories.jobs_repo import JobsRepository
from app.repositories.works_repo import WorksRepository
from app.storage.layout import LibraryLayout


@pytest.fixture
async def archive(tmp_path):
    db = DatabaseManager(tmp_path / "dy_vault.db")
    await db.initialize()
    upgrade_database(db.db_path)
    works = WorksRepository(db, LibraryLayout(tmp_path / "library"))
    try:
        yield db, works, JobsRepository(db, works)
    finally:
        await db.close()
