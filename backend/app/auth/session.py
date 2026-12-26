import base64
import hashlib
import hmac
import json
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import HTTPException, Request, status

from app.config import settings
from app.db.crypto import blind_index, decrypt_field, encrypt_field
from app.db.database import get_connection


@dataclass(frozen=True)
class User:
    id: str
    google_sub: str
    email: str
    name: str | None = None
    picture: str | None = None


def _b64_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def create_signed_token(payload: dict, ttl_seconds: int) -> str:
    body = {
        **payload,
        "exp": int(time.time()) + ttl_seconds,
    }
    encoded_body = _b64_encode(
        json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    signature = hmac.new(
        settings.session_secret.encode("utf-8"),
        encoded_body.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{encoded_body}.{_b64_encode(signature)}"


def verify_signed_token(token: str) -> dict | None:
    if "." not in token:
        return None
    encoded_body, encoded_sig = token.split(".", 1)
    expected_sig = hmac.new(
        settings.session_secret.encode("utf-8"),
        encoded_body.encode("ascii"),
        hashlib.sha256,
    ).digest()
    try:
        actual_sig = _b64_decode(encoded_sig)
    except Exception:
        return None

    if not hmac.compare_digest(expected_sig, actual_sig):
        return None

    try:
        payload = json.loads(_b64_decode(encoded_body).decode("utf-8"))
    except Exception:
        return None

    if not isinstance(payload, dict):
        return None
    if int(payload.get("exp", 0)) < int(time.time()):
        return None
    return payload


def upsert_google_user(
    google_sub: str,
    email: str,
    name: str | None = None,
    picture: str | None = None,
) -> User:
    now = datetime.now(timezone.utc).isoformat()
    sub_hash = blind_index(google_sub)
    enc_email = encrypt_field(email)
    enc_name = encrypt_field(name)
    enc_picture = encrypt_field(picture)

    with get_connection() as conn:
        existing = conn.execute(
            """
            SELECT id, google_sub
            FROM users
            WHERE google_sub = ? OR google_sub = ?
            """,
            (sub_hash, google_sub),
        ).fetchone()

        if existing is not None:
            conn.execute(
                """
                UPDATE users
                SET google_sub = ?, email = ?, name = ?, picture = ?
                WHERE id = ?
                """,
                (sub_hash, enc_email, enc_name, enc_picture, existing["id"]),
            )
            return User(
                id=existing["id"],
                google_sub=sub_hash,
                email=email,
                name=name,
                picture=picture,
            )

        user_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO users (id, google_sub, email, name, picture, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, sub_hash, enc_email, enc_name, enc_picture, now),
        )
        return User(
            id=user_id,
            google_sub=sub_hash,
            email=email,
            name=name,
            picture=picture,
        )


def get_user_by_id(user_id: str) -> User | None:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT id, google_sub, email, name, picture FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    if row is None:
        return None
    return User(
        id=row["id"],
        google_sub=row["google_sub"],
        email=decrypt_field(row["email"]) or "",
        name=decrypt_field(row["name"]),
        picture=decrypt_field(row["picture"]),
    )


def create_session(user_id: str, ttl_seconds: int | None = None) -> str:
    ttl = ttl_seconds if ttl_seconds is not None else settings.session_ttl_seconds
    session_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    expires_at = datetime.fromtimestamp(now.timestamp() + ttl, tz=timezone.utc)
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO sessions (id, user_id, created_at, expires_at)
            VALUES (?, ?, ?, ?)
            """,
            (session_id, user_id, now.isoformat(), expires_at.isoformat()),
        )
    return session_id


def revoke_session(session_id: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE sessions
            SET revoked_at = ?
            WHERE id = ? AND revoked_at IS NULL
            """,
            (now, session_id),
        )


def is_session_active(session_id: str, user_id: str) -> bool:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT expires_at, revoked_at
            FROM sessions
            WHERE id = ? AND user_id = ?
            """,
            (session_id, user_id),
        ).fetchone()
    if row is None or row["revoked_at"] is not None:
        return False
    try:
        expires_at = datetime.fromisoformat(row["expires_at"])
    except ValueError:
        return False
    return expires_at > datetime.now(timezone.utc)


def get_current_user(request: Request) -> User:
    if not settings.auth_enabled:
        return User(
            id="local-dev",
            google_sub="local-dev",
            email="local@tracebench.dev",
            name="Local Developer",
        )

    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    payload = verify_signed_token(token)
    if not payload or "uid" not in payload or "sid" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session",
        )

    user_id = str(payload["uid"])
    session_id = str(payload["sid"])
    if not is_session_active(session_id, user_id):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has been revoked or expired",
        )

    user = get_user_by_id(user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )
    return user
