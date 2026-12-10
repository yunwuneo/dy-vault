import base64
import binascii
import fcntl
import json
import logging
import os
import re
import stat
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr


class MasterKeyError(ValueError):
    pass


class CredentialDecryptionError(ValueError):
    pass


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii")


def _decode(value: str) -> bytes:
    if re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", value) is None:
        raise ValueError("Invalid base64url encoding")
    decoded = base64.b64decode(value, altchars=b"-_", validate=True)
    if _encode(decoded) != value:
        raise ValueError("Invalid base64url encoding")
    return decoded


def _decode_credential(value: str) -> tuple[bytes, bytes]:
    version, nonce, ciphertext = value.split(":")
    if version != "v1" or len(nonce) != 16:
        raise ValueError("Invalid encrypted credential format")
    nonce_bytes = _decode(nonce)
    ciphertext_bytes = _decode(ciphertext)
    if len(nonce_bytes) != 12 or len(ciphertext_bytes) < 16:
        raise ValueError("Invalid encrypted credential format")
    return nonce_bytes, ciphertext_bytes


def is_valid_encrypted_credential(value: str) -> bool:
    if not isinstance(value, str):
        return False
    try:
        _decode_credential(value)
    except ValueError:
        return False
    return True


def parse_master_key(raw: str) -> bytes:
    if re.fullmatch(r"[0-9a-fA-F]{64}", raw):
        return bytes.fromhex(raw)
    if len(raw) == 44:
        try:
            key = _decode(raw)
        except (ValueError, binascii.Error):
            pass
        else:
            if len(key) == 32:
                return key
    raise MasterKeyError("Master key must encode exactly 32 bytes as padded base64url or hex")


def _read_master_key(path: Path, logger: logging.Logger) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        mode = os.fstat(file.fileno()).st_mode
        if not stat.S_ISREG(mode):
            raise MasterKeyError("The master key must be a regular file")
        if stat.S_IMODE(mode) & 0o077:
            logger.warning(
                "Master key file permissions are too broad. Set secret.key to mode 0600."
            )
        return parse_master_key(file.read(66).decode("ascii").removesuffix("\n"))


def _load_or_create_key_file(data_dir: Path, logger: logging.Logger) -> bytes:
    path = data_dir / "secret.key"
    # Serialize initial reads and writes across processes using the data directory inode.
    directory_fd = os.open(data_dir, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory_fd, fcntl.LOCK_EX)
        try:
            return _read_master_key(path, logger)
        except FileNotFoundError:
            pass
        key = os.urandom(32)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return _read_master_key(path, logger)
        try:
            with os.fdopen(fd, "wb") as file:
                os.fchmod(file.fileno(), 0o600)
                file.write(_encode(key).encode("ascii"))
                file.flush()
                os.fsync(file.fileno())
        except OSError:
            path.unlink(missing_ok=True)
            raise
        os.fsync(directory_fd)
        return key
    finally:
        os.close(directory_fd)


def load_or_create_master_key(
    secret_key: SecretStr | None, data_dir: Path, logger: logging.Logger | None = None
) -> bytes:
    if secret_key is not None:
        return parse_master_key(secret_key.get_secret_value())
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        return _load_or_create_key_file(data_dir, logger or logging.getLogger(__name__))
    except (OSError, UnicodeError):
        raise MasterKeyError("Could not load or create secret.key") from None


def notification_channel_aad(channel_id: int) -> bytes:
    if channel_id < 1:
        raise ValueError("Notification channel ID must be positive")
    return f"dy-vault:notification_channel:{channel_id}:config:v1".encode("utf-8")


class CredentialCipher:
    def __init__(self, master_key: bytes) -> None:
        if len(master_key) != 32:
            raise MasterKeyError("AES-256-GCM requires a 32-byte master key")
        self._cipher = AESGCM(master_key)

    @staticmethod
    def _aad(account_id: int) -> bytes:
        return f"dy-vault:account:{account_id}:credentials:v1".encode("utf-8")

    def encrypt_text(self, account_id: int, plaintext: str) -> str:
        return self.encrypt_text_with_aad(self._aad(account_id), plaintext)

    def decrypt_text(self, account_id: int, encrypted: str) -> str:
        return self.decrypt_text_with_aad(self._aad(account_id), encrypted)

    def encrypt_json(self, account_id: int, value: Any) -> str:
        return self.encrypt_json_with_aad(self._aad(account_id), value)

    def decrypt_json(self, account_id: int, encrypted: str) -> Any:
        return self.decrypt_json_with_aad(self._aad(account_id), encrypted)

    def encrypt_text_with_aad(self, aad: bytes, plaintext: str) -> str:
        nonce = os.urandom(12)
        ciphertext = self._cipher.encrypt(nonce, plaintext.encode("utf-8"), aad)
        return f"v1:{_encode(nonce)}:{_encode(ciphertext)}"

    def decrypt_text_with_aad(self, aad: bytes, encrypted: str) -> str:
        try:
            nonce, ciphertext = _decode_credential(encrypted)
            plaintext = self._cipher.decrypt(nonce, ciphertext, aad)
            return plaintext.decode("utf-8")
        except (InvalidTag, ValueError, binascii.Error):
            raise CredentialDecryptionError("Could not decrypt credentials") from None

    def encrypt_json_with_aad(self, aad: bytes, value: Any) -> str:
        return self.encrypt_text_with_aad(aad, json.dumps(value, ensure_ascii=False))

    def decrypt_json_with_aad(self, aad: bytes, encrypted: str) -> Any:
        try:
            return json.loads(self.decrypt_text_with_aad(aad, encrypted))
        except json.JSONDecodeError:
            raise CredentialDecryptionError("Could not decrypt credentials") from None
