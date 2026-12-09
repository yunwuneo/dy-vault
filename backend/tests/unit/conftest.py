import base64
import hashlib
import json
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from argon2 import PasswordHasher


@pytest.fixture
def argon2_hash() -> str:
    return PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1).hash("test password")


@pytest.fixture
def scrypt_hash() -> str:
    def encode(data: bytes) -> str:
        return base64.b64encode(data).decode().rstrip("=")

    salt = b"offline test salt"
    digest = hashlib.scrypt(b"test password", salt=salt, n=128, r=8, p=1, dklen=32)
    return f"$scrypt$ln=7,r=8,p=1${encode(salt)}${encode(digest)}"


@pytest.fixture
def app_client():
    @asynccontextmanager
    async def client(app, *, raise_app_exceptions=True):
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=raise_app_exceptions)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as session:
                yield session

    return client


@pytest.fixture
def douyin_fixture():
    def load(name):
        directory = Path(__file__).parents[1] / "fixtures" / "douyin"
        return json.loads((directory / f"{name}.json").read_text(encoding="utf-8"))

    return load
