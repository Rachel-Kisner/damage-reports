import base64
from dataclasses import dataclass
import hashlib
import hmac
import os
import secrets
import sqlite3

from ...database import get_connection
from .schemas import UserRole

PASSWORD_HASH_ITERATIONS = 600_000
SESSION_COOKIE_NAME = "damage_reports_session"
SESSION_COOKIE_MAX_AGE = 10 * 365 * 24 * 60 * 60


@dataclass(frozen=True)
class AuthenticatedUser:
    id: int
    full_name: str
    username: str
    role: UserRole | None
    settlement_id: int | None = None  # SPRINT 3 - NEW


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PASSWORD_HASH_ITERATIONS,
    )
    salt_text = base64.urlsafe_b64encode(salt).decode("ascii")
    hash_text = base64.urlsafe_b64encode(password_hash).decode("ascii")
    return (
        f"pbkdf2_sha256${PASSWORD_HASH_ITERATIONS}"
        f"${salt_text}${hash_text}"
    )


def verify_password(password: str, encoded_hash: str) -> bool:
    try:
        algorithm, iterations_text, salt_text, expected_hash_text = (
            encoded_hash.split("$")
        )
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(iterations_text)
        salt = base64.urlsafe_b64decode(salt_text.encode("ascii"))
        expected_hash = base64.urlsafe_b64decode(
            expected_hash_text.encode("ascii")
        )
    except (AttributeError, ValueError, UnicodeEncodeError):
        return False

    actual_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return hmac.compare_digest(actual_hash, expected_hash)


def cookie_secure_enabled() -> bool:
    configured_value = os.getenv("AUTH_COOKIE_SECURE", "true").lower()
    if configured_value not in {"true", "false"}:
        raise RuntimeError("AUTH_COOKIE_SECURE must be 'true' or 'false'")
    return configured_value == "true"


def _authenticated_user(row: sqlite3.Row) -> AuthenticatedUser:
    return AuthenticatedUser(
        id=row["id"],
        full_name=row["fullName"],
        username=row["username"],
        role=UserRole(row["role"]) if row["role"] is not None else None,
        settlement_id=row["settlementId"],  # SPRINT 3 - NEW
    )


def create_session(
    username: str,
    password: str,
) -> tuple[AuthenticatedUser, str] | None:
    connection = get_connection()
    try:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            """
            SELECT id, fullName, username, passwordHash, role, settlementId
            FROM User
            WHERE username = ?
            """,
            (username.strip(),),
        ).fetchone()
        if row is None or not verify_password(password, row["passwordHash"]):
            return None

        user = _authenticated_user(row)
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "INSERT INTO UserSession (userId, tokenHash) VALUES (?, ?)",
            (user.id, token_hash),
        )
        connection.commit()
        return user, token
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()


def get_session_user(token: str) -> AuthenticatedUser | None:
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    connection = get_connection()
    try:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            """
            SELECT User.id, User.fullName, User.username, User.role,
                   User.settlementId
            FROM UserSession
            JOIN User ON User.id = UserSession.userId
            WHERE UserSession.tokenHash = ?
            """,
            (token_hash,),
        ).fetchone()
    finally:
        connection.close()

    return None if row is None else _authenticated_user(row)


def delete_session(token: str) -> None:
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    connection = get_connection()
    try:
        connection.execute("DELETE FROM UserSession WHERE tokenHash = ?", (token_hash,))
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()
