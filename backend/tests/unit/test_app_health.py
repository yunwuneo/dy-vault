from datetime import UTC, datetime, timedelta

import pytest
from pydantic import BaseModel, field_validator

from app import __version__
from app.api.errors import AppError
from app.config import Settings
from app.main import create_app
from app.security.auth import generate_session_token, hash_token_sha256


async def test_health_and_default_docs(tmp_path, app_client):
    async with app_client(
        create_app(Settings(data_dir=tmp_path, library_dir=tmp_path / "library"))
    ) as client:
        response = await client.get("/api/v1/system/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "version": __version__, "auth_mode": "local"}
        assert (await client.get("/api/docs")).status_code == 200
        assert (await client.get("/api/openapi.json")).status_code == 200


async def test_static_frontend_and_reserved_api_paths(tmp_path, app_client):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>dy-vault</html>")
    (dist / "example.js").write_text("console.log('test')")
    private = tmp_path / "private.txt"
    private.write_text("private")
    (dist / "escape.txt").symlink_to(private)

    settings = Settings(
        data_dir=tmp_path / "data", library_dir=tmp_path / "library", frontend_dist_dir=dist
    )
    async with app_client(create_app(settings)) as client:
        for path in ("/", "/nested/route", "/index.html"):
            assert (await client.get(path)).text == "<html>dy-vault</html>"
        response = await client.head("/")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/html")
        assert response.content == b""
        for path in ("/", "/nested/route"):
            response = await client.post(path)
            assert response.status_code == 404
            assert response.json()["error"]["details"] == {}
        assert (await client.get("/example.js")).text == "console.log('test')"
        for path in (
            "/api",
            "/api/v1/nonexistent",
            "/health",
            "/health/",
            "/health/nested",
            "/escape.txt",
            "/%2e%2e/private.txt",
            "http://testserver//etc/passwd",
        ):
            response = await client.get(path)
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "NOT_FOUND"
            assert response.json()["error"]["details"] == {}
        assert (await client.post("/api/v1/nonexistent")).json()["error"]["code"] == "NOT_FOUND"
        assert (await client.post("/api/v1/system/health")).status_code == 405


@pytest.mark.parametrize("enable_docs", [None, True])
async def test_password_mode_docs(tmp_path, enable_docs, app_client):
    app = create_app(
        Settings(
            auth_mode="password",
            admin_password="test password",
            data_dir=tmp_path,
            library_dir=tmp_path / "library",
            enable_docs=enable_docs,
        )
    )
    async with app_client(app) as client:
        assert (await client.get("/api/v1/system/health")).json()["auth_mode"] == "password"
        assert app.state.password_hash.startswith("$argon2id$")
        paths = ("/api/openapi.json", "/api/docs", "/api/redoc")
        for path in paths:
            assert (await client.get(path)).status_code == (401 if enable_docs else 404)
        token = generate_session_token()
        token_hash = hash_token_sha256(token)
        await app.state.session_store.create(
            token_hash,
            app.state.password_fingerprint,
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
        client.cookies.set("dy_vault_session", token)
        for path in paths:
            response = await client.get(path)
            assert response.status_code == (200 if enable_docs else 404)
            if enable_docs:
                assert response.headers["cache-control"] == "no-store"


async def test_validation_error_and_unknown_error_never_expose_credentials(tmp_path, app_client):
    app = create_app(Settings(data_dir=tmp_path, library_dir=tmp_path / "library"))

    class Payload(BaseModel):
        password: str

        @field_validator("password")
        @classmethod
        def invalid_password(cls, value: str) -> str:
            raise ValueError(f"Cannot use {value}")

    @app.post("/validate")
    def validate(payload: Payload):
        return payload

    @app.get("/fail")
    def fail():
        raise RuntimeError("Authorization: Bearer private-value")

    @app.get("/empty-details")
    def empty_details():
        raise AppError(404, "NOT_FOUND", "Not found", details=None)

    async with app_client(app, raise_app_exceptions=False) as client:
        response = await client.post("/validate", json={"password": "private-value"})
        assert response.status_code == 422
        assert response.json() == {
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "Request validation failed",
                "details": {"issues": [{"loc": ["body", "password"], "type": "value_error"}]},
            }
        }
        assert "private-value" not in response.text
        response = await client.get("/fail")
        assert response.status_code == 500
        assert response.json() == {
            "error": {"code": "INTERNAL_ERROR", "message": "Internal server error", "details": {}}
        }
        assert (await client.get("/empty-details")).json()["error"]["details"] == {}
