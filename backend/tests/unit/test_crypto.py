import base64
import logging
import stat
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import SecretStr

from app.security.crypto import (
    CredentialCipher,
    CredentialDecryptionError,
    MasterKeyError,
    is_valid_encrypted_credential,
    load_or_create_master_key,
    notification_channel_aad,
    parse_master_key,
)


def test_credentials_round_trip_and_random_nonce():
    cipher = CredentialCipher(b"a" * 32)
    value = {"cookie": "测试数据"}
    encrypted = cipher.encrypt_json(1, value)
    assert cipher.decrypt_json(1, encrypted) == value
    assert cipher.decrypt_text(1, cipher.encrypt_text(1, "abc")) == "abc"
    assert encrypted != cipher.encrypt_json(1, value)
    with pytest.raises(CredentialDecryptionError):
        cipher.decrypt_json(2, encrypted)

    version, nonce, ciphertext = encrypted.split(":")
    modified = bytearray(base64.urlsafe_b64decode(ciphertext))
    modified[0] ^= 1
    tampered = base64.urlsafe_b64encode(modified).decode()
    with pytest.raises(CredentialDecryptionError):
        cipher.decrypt_text(1, f"{version}:{nonce}:{tampered}")


def test_notification_aad_round_trip_and_isolation():
    cipher = CredentialCipher(b"a" * 32)
    config = {"signing_secret": "测试配置"}
    aad = notification_channel_aad(7)
    encrypted = cipher.encrypt_json_with_aad(aad, config)

    assert cipher.decrypt_json_with_aad(aad, encrypted) == config
    with pytest.raises(CredentialDecryptionError):
        cipher.decrypt_json_with_aad(notification_channel_aad(8), encrypted)
    with pytest.raises(CredentialDecryptionError):
        cipher.decrypt_json(7, encrypted)
    with pytest.raises(CredentialDecryptionError):
        cipher.decrypt_json_with_aad(aad, cipher.encrypt_json(7, config))


@pytest.mark.parametrize("channel_id", [0, -1])
def test_notification_aad_requires_positive_id(channel_id):
    with pytest.raises(ValueError, match="positive"):
        notification_channel_aad(channel_id)


@pytest.mark.parametrize("encrypted", ["", "v2:AA==:AA==", "v1:AAAA:AAAA", "v1:!!!:AAA="])
def test_invalid_ciphertext(encrypted):
    with pytest.raises(CredentialDecryptionError, match="Could not decrypt credentials"):
        CredentialCipher(b"a" * 32).decrypt_text(1, encrypted)


def test_encrypted_credential_format_requires_an_exact_nonce_and_canonical_ciphertext():
    nonce = "A" * 16
    tag = "A" * 22 + "=="
    assert is_valid_encrypted_credential(f"v1:{nonce}:{tag}")
    for invalid in (
        f"v2:{nonce}:{tag}",
        f"v1:{nonce[:-1]}=:{tag}",
        f"v1:{nonce}:{'A' * 20}",
        f"v1:{nonce}:{tag.rstrip('=')}",
        f"v1:{nonce}:{'A' * 21}B==",
        f"v1:{nonce}:+{tag[1:]}",
    ):
        assert not is_valid_encrypted_credential(invalid)


def test_key_generation_is_concurrent_and_private(tmp_path):
    with ThreadPoolExecutor(max_workers=8) as pool:
        keys = list(pool.map(lambda _: load_or_create_master_key(None, tmp_path), range(16)))
    assert len(set(keys)) == 1
    assert len(keys[0]) == 32
    assert stat.S_IMODE((tmp_path / "secret.key").stat().st_mode) == 0o600


def test_environment_key_takes_precedence(tmp_path):
    (tmp_path / "secret.key").write_bytes(b"corrupt")
    key = b"a" * 32
    assert load_or_create_master_key(SecretStr(key.hex()), tmp_path) == key


def test_broad_permissions_logged(tmp_path, caplog):
    key = load_or_create_master_key(None, tmp_path)
    (tmp_path / "secret.key").chmod(0o644)
    with caplog.at_level(logging.WARNING):
        assert load_or_create_master_key(None, tmp_path) == key
    assert "0600" in caplog.text


def test_invalid_key_fails_closed(tmp_path):
    path = tmp_path / "secret.key"
    path.write_bytes(b"corrupt")
    with pytest.raises(MasterKeyError):
        load_or_create_master_key(None, tmp_path)
    assert path.read_bytes() == b"corrupt"


def test_master_key_symlink_is_rejected(tmp_path):
    target = tmp_path / "target"
    target.write_text((b"k" * 32).hex())
    path = tmp_path / "secret.key"
    path.symlink_to(target)
    with pytest.raises(MasterKeyError):
        load_or_create_master_key(None, tmp_path)
    assert path.is_symlink()
    assert target.read_text() == (b"k" * 32).hex()


def test_master_key_directory_is_rejected(tmp_path):
    path = tmp_path / "secret.key"
    path.mkdir()
    with pytest.raises(MasterKeyError):
        load_or_create_master_key(None, tmp_path)
    assert path.is_dir()


def test_noncanonical_master_key_base64url_is_rejected():
    with pytest.raises(MasterKeyError):
        parse_master_key("A" * 42 + "B=")
