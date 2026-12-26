import base64
import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings

_ENC_PREFIX = "enc:v1:"


def _derive_fernet_key() -> bytes:
    """
    Derive a valid 32-byte URL-safe base64 Fernet key from TRACEBENCH_DB_ENCRYPTION_KEY
    (or fall back to session_secret in local development).
    """
    raw_secret = settings.db_encryption_key or settings.session_secret
    digest = hashlib.sha256(f"tracebench-db-key:{raw_secret}".encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def _get_fernet() -> Fernet:
    return Fernet(_derive_fernet_key())


def encrypt_field(plaintext: str | None) -> str | None:
    if plaintext is None:
        return None
    if plaintext.startswith(_ENC_PREFIX):
        return plaintext
    token = _get_fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")
    return f"{_ENC_PREFIX}{token}"


def decrypt_field(value: str | None) -> str | None:
    if value is None:
        return None
    if not value.startswith(_ENC_PREFIX):
        # Backward compatibility for unencrypted dev rows
        return value
    token = value[len(_ENC_PREFIX):].encode("ascii")
    try:
        return _get_fernet().decrypt(token).decode("utf-8")
    except InvalidToken:
        return "[decryption-failed]"


def blind_index(value: str) -> str:
    """
    Deterministic HMAC-SHA256 blind index for looking up encrypted identifiers
    (e.g., google_sub) without storing the raw identifier in plaintext.
    """
    raw_secret = settings.db_encryption_key or settings.session_secret
    return hmac.new(
        f"tracebench-blind-index:{raw_secret}".encode("utf-8"),
        value.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
