import base64
from ipaddress import ip_network

import pytest
from pydantic import ValidationError

from app.config import Settings


def test_defaults():
    settings = Settings()
    assert settings.auth_mode == "local"
    assert settings.docs_enabled
    assert settings.trusted_proxies == []
    assert settings.session_ttl_days == 14


@pytest.mark.parametrize("name", ["data_dir", "library_dir"])
@pytest.mark.parametrize("value", ["", " \t\n"])
def test_blank_directory_is_rejected(monkeypatch, name, value):
    with pytest.raises(ValidationError, match="Directory path must not be blank"):
        Settings(**{name: value})
    monkeypatch.setenv(f"DY_VAULT_{name.upper()}", value)
    with pytest.raises(ValidationError, match="Directory path must not be blank"):
        Settings()


@pytest.mark.parametrize("mode", ["", "local ", "pasword", "PASSWORD"])
def test_invalid_auth_mode_fails_closed(monkeypatch, mode):
    monkeypatch.setenv("DY_VAULT_AUTH_MODE", mode)
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize("password", [None, "", " \t"])
def test_password_mode_requires_nonempty_password(password):
    with pytest.raises(ValidationError, match="requires an administrator password"):
        Settings(auth_mode="password", admin_password=password)


def test_docs_override():
    settings = Settings(auth_mode="password", admin_password="test password")
    assert not settings.docs_enabled
    assert Settings(auth_mode="password", admin_password="test", enable_docs=True).docs_enabled
    assert not Settings(enable_docs=False).docs_enabled


def test_supported_password_hashes(argon2_hash, scrypt_hash):
    for value in (argon2_hash, scrypt_hash):
        settings = Settings(auth_mode="password", admin_password_hash=value)
        assert settings.admin_password_hash.get_secret_value() == value


@pytest.mark.parametrize(
    "value",
    [
        "$argon2id$broken",
        "$argon2id$v=19$m=7,t=1,p=1$c2FsdHNhbHQ$YWJjZA",
        "$scrypt$ln=40,r=8,p=1$c2FsdA$YWJjZA",
        "$scrypt$ln=7,r=8,p=1$.$dGVzdA",
        "fake",
    ],
)
def test_invalid_hash_rejected_with_plaintext_fallback(value):
    with pytest.raises(ValidationError, match="Invalid Argon2id or scrypt") as error:
        Settings(auth_mode="password", admin_password_hash=value, admin_password="fallback")
    assert value not in str(error.value)


def test_master_key_encodings():
    key = b"k" * 32
    for encoded in (key.hex(), base64.urlsafe_b64encode(key).decode()):
        assert Settings(secret_key=encoded).secret_key.get_secret_value() == encoded


@pytest.mark.parametrize("value", ["x" * 64, "aa" * 31, "A" * 43, "+" + "A" * 42 + "=", " "])
def test_invalid_master_key_rejected(value):
    with pytest.raises(ValidationError):
        Settings(secret_key=value)


def test_trusted_proxies_from_environment(monkeypatch):
    monkeypatch.setenv("DY_VAULT_TRUSTED_PROXIES", " 172.17.0.0/16 , 2001:db8::/32 ")
    assert Settings().trusted_proxies == [ip_network("172.17.0.0/16"), ip_network("2001:db8::/32")]
    monkeypatch.setenv("DY_VAULT_TRUSTED_PROXIES", "")
    assert Settings().trusted_proxies == []
    monkeypatch.setenv("DY_VAULT_TRUSTED_PROXIES", "172.17.0.0/16, invalid")
    with pytest.raises(ValidationError):
        Settings()


def test_notification_allowlist_is_validated_when_constructing_settings(monkeypatch):
    monkeypatch.setenv("DY_VAULT_WEBHOOK_ALLOWED_HOSTS", " alerts.example.com, 10.0.0.0/8, ::1 ")
    assert Settings().webhook_allowed_hosts == ["alerts.example.com", "10.0.0.0/8", "::1"]
    monkeypatch.setenv("DY_VAULT_WEBHOOK_ALLOWED_HOSTS", "alerts.example.com,10.0.0.0/99")
    with pytest.raises(ValidationError, match="webhook_allowed_hosts"):
        Settings()
