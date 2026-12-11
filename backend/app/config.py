import json
from ipaddress import IPv4Network, IPv6Network
from pathlib import Path
from typing import Annotated, Literal

from argon2.exceptions import InvalidHashError
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.security.auth import validate_password_hash
from app.security.crypto import parse_master_key
from app.security.url_guard import OutboundUrlPolicy
from app.storage.paths import parse_storage_allowed_root


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DY_VAULT_", extra="ignore", hide_input_in_errors=True
    )

    auth_mode: Literal["local", "password"] = "local"
    admin_password_hash: SecretStr | None = None
    admin_password: SecretStr | None = None
    secret_key: SecretStr | None = None
    trusted_proxies: Annotated[list[IPv4Network | IPv6Network], NoDecode] = Field(
        default_factory=list
    )
    cookie_secure: Literal["auto", "true", "false"] = "auto"
    enable_docs: bool | None = None
    allow_private_webhooks: bool = False
    webhook_allowed_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)
    scheduler_enabled: bool = True
    scheduler_interval_seconds: float = Field(default=30, gt=0, allow_inf_nan=False)
    sse_max_connections: int = Field(default=20, ge=1, le=500)
    sse_heartbeat_seconds: float = Field(default=20, gt=0, allow_inf_nan=False)
    session_ttl_days: int = Field(default=14, ge=1, le=365)
    data_dir: Path = Path("/data")
    library_dir: Path = Path("/library")
    storage_allowed_roots: Annotated[list[Path], NoDecode] = Field(default_factory=list)
    import_dir: Path | None = Path("/import")
    import_max_upload_mb: int = Field(default=4096, ge=1)
    import_max_upload_files: int = Field(default=500, ge=1, le=999999)
    import_scan_max_depth: int = Field(default=16, ge=1, le=16)
    import_scan_max_entries: int = Field(default=50000, ge=1)
    import_scan_max_files: int = Field(default=20000, ge=1)
    import_scan_timeout_seconds: int = Field(default=120, ge=1)
    import_preview_ttl_hours: int = Field(default=24, ge=1, le=8760)
    frontend_dist_dir: Path | None = None
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @field_validator("enable_docs", "frontend_dist_dir", "secret_key", "import_dir", mode="before")
    @classmethod
    def empty_to_none(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("data_dir", "library_dir", mode="before")
    @classmethod
    def reject_blank_directory(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            raise ValueError("Directory path must not be blank")
        return value

    @field_validator("admin_password", "admin_password_hash")
    @classmethod
    def blank_password_is_unset(cls, value: SecretStr | None) -> SecretStr | None:
        return value if value and value.get_secret_value().strip() else None

    @field_validator("admin_password_hash")
    @classmethod
    def valid_password_hash(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None:
            try:
                validate_password_hash(value.get_secret_value())
            except (ValueError, InvalidHashError):
                raise ValueError("Invalid Argon2id or scrypt administrator password hash") from None
        return value

    @field_validator("secret_key")
    @classmethod
    def valid_master_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None:
            parse_master_key(value.get_secret_value())
        return value

    @field_validator("trusted_proxies", mode="before")
    @classmethod
    def parse_trusted_proxies(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",")] if value.strip() else []
        return value

    @field_validator("storage_allowed_roots", mode="before")
    @classmethod
    def parse_storage_allowed_roots(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            value = (
                json.loads(value) if value.startswith("[")
                else [part.strip() for part in value.split(",")] if value else []
            )
            if not isinstance(value, list):
                raise ValueError("Storage roots must be a list of paths")
        if isinstance(value, (list, tuple)):
            if any(not isinstance(entry, (str, Path)) for entry in value):
                raise ValueError("Storage roots must be paths")
            return [parse_storage_allowed_root(entry) for entry in value]
        return value

    @field_validator("webhook_allowed_hosts", mode="before")
    @classmethod
    def parse_webhook_allowed_hosts(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @field_validator("webhook_allowed_hosts")
    @classmethod
    def validate_webhook_allowed_hosts(cls, value: list[str]) -> list[str]:
        OutboundUrlPolicy(allowed_hosts=tuple(value))
        return value

    @model_validator(mode="after")
    def require_admin_password(self) -> "Settings":
        if self.auth_mode == "password" and not (self.admin_password_hash or self.admin_password):
            raise ValueError("Password mode requires an administrator password or password hash")
        if self.import_dir is not None:
            if not self.import_dir.is_absolute() or ".." in self.import_dir.parts:
                raise ValueError("Import directory must be an absolute path without parent traversal")
            for root in (self.import_dir, self.import_dir.resolve()):
                if root == Path("/") or any(
                    root.is_relative_to(Path("/") / name)
                    for name in ("proc", "sys", "dev", "etc", "run", "root")
                ):
                    raise ValueError("Import directory is in a restricted location")
                for private in (self.data_dir.resolve(), self.library_dir.resolve()):
                    if root.is_relative_to(private) or private.is_relative_to(root):
                        raise ValueError("Import, data and library directories must be separate")
        return self

    @property
    def docs_enabled(self) -> bool:
        return self.auth_mode == "local" if self.enable_docs is None else self.enable_docs
