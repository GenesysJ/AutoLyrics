"""Password hashing, account storage and opaque web sessions."""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_PASSWORD_HASHER = PasswordHasher(time_cost=3, memory_cost=65_536, parallelism=2)
_DUMMY_PASSWORD_HASH = _PASSWORD_HASHER.hash(secrets.token_urlsafe(32))


@dataclass(frozen=True, slots=True)
class User:
    """Public, non-secret account details."""

    user_id: str
    username: str
    created_at: str


@dataclass(frozen=True, slots=True)
class Session:
    """Authenticated user and the CSRF token hash stored for the session."""

    user: User
    csrf_hash: str


class DuplicateUsernameError(ValueError):
    """Raised when an account name is already in use."""


class AuthStore:
    """SQLite account and session store; raw session and CSRF tokens are never persisted."""

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path
        self.database_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._initialize()

    def create_user(self, username: str, password: str) -> User:
        """Create an account using an Argon2id password hash."""
        password_hash = hash_password(password)
        created_at = datetime.now(UTC).isoformat()
        user_id = secrets.token_hex(16)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(
                    "INSERT INTO users (user_id, username, password_hash, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (user_id, username, password_hash, created_at),
                )
            except sqlite3.IntegrityError as exc:
                raise DuplicateUsernameError("Ce nom d'utilisateur est déjà utilisé.") from exc
        return User(user_id=user_id, username=username, created_at=created_at)

    def verify_user(self, username: str, password: str) -> User | None:
        """Verify credentials without revealing whether an account exists."""
        with self._connection() as connection:
            row = connection.execute(
                "SELECT user_id, username, password_hash, created_at "
                "FROM users WHERE username = ? COLLATE NOCASE",
                (username,),
            ).fetchone()

        password_hash = row["password_hash"] if row is not None else _DUMMY_PASSWORD_HASH
        valid = verify_password(password_hash, password)
        if not valid or row is None:
            return None

        if _PASSWORD_HASHER.check_needs_rehash(password_hash):
            upgraded_hash = hash_password(password)
            with self._connection() as connection:
                connection.execute(
                    "UPDATE users SET password_hash = ? WHERE user_id = ?",
                    (upgraded_hash, row["user_id"]),
                )
        return User(
            user_id=row["user_id"],
            username=row["username"],
            created_at=row["created_at"],
        )

    def get_user(self, user_id: str) -> User | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT user_id, username, created_at FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        if row is None:
            return None
        return User(row["user_id"], row["username"], row["created_at"])

    def list_users(self) -> list[User]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT user_id, username, created_at FROM users ORDER BY created_at"
            ).fetchall()
        return [User(row["user_id"], row["username"], row["created_at"]) for row in rows]

    def create_session(self, user_id: str, lifetime_days: int) -> tuple[str, str]:
        """Create random bearer and CSRF tokens; only SHA-256 token hashes reach SQLite."""
        session_token = secrets.token_urlsafe(48)
        csrf_token = secrets.token_urlsafe(32)
        now = datetime.now(UTC)
        expires_at = (now + timedelta(days=lifetime_days)).isoformat()
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO sessions (
                    token_hash, user_id, csrf_hash, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?)""",
                (
                    _token_hash(session_token),
                    user_id,
                    _token_hash(csrf_token),
                    now.isoformat(),
                    expires_at,
                ),
            )
        return session_token, csrf_token

    def get_session(self, session_token: str) -> Session | None:
        with self._connection() as connection:
            row = connection.execute(
                """SELECT users.user_id, users.username, users.created_at,
                          sessions.csrf_hash
                   FROM sessions
                   JOIN users ON users.user_id = sessions.user_id
                   WHERE sessions.token_hash = ? AND sessions.expires_at > ?""",
                (_token_hash(session_token), datetime.now(UTC).isoformat()),
            ).fetchone()
        if row is None:
            return None
        return Session(
            user=User(row["user_id"], row["username"], row["created_at"]),
            csrf_hash=row["csrf_hash"],
        )

    def delete_session(self, session_token: str) -> None:
        with self._connection() as connection:
            connection.execute(
                "DELETE FROM sessions WHERE token_hash = ?",
                (_token_hash(session_token),),
            )

    def consume_rate_limit(self, key: str, *, maximum: int, window_seconds: int) -> int:
        """Consume one rate-limit attempt and return remaining attempts (zero when blocked)."""
        now = time.time()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT window_started, attempts FROM rate_limits WHERE rate_key = ?",
                (key,),
            ).fetchone()
            if row is None or now - row["window_started"] >= window_seconds:
                connection.execute(
                    """INSERT INTO rate_limits (rate_key, window_started, attempts)
                       VALUES (?, ?, 1)
                       ON CONFLICT(rate_key) DO UPDATE SET
                         window_started=excluded.window_started, attempts=1""",
                    (key, now),
                )
                return maximum - 1
            if row["attempts"] >= maximum:
                return 0
            connection.execute(
                "UPDATE rate_limits SET attempts = attempts + 1 WHERE rate_key = ?",
                (key,),
            )
            return maximum - row["attempts"] - 1

    def clear_rate_limit(self, key: str) -> None:
        with self._connection() as connection:
            connection.execute("DELETE FROM rate_limits WHERE rate_key = ?", (key,))

    def cleanup_expired(self) -> None:
        """Delete expired sessions and stale rate-limit state."""
        now = datetime.now(UTC).isoformat()
        cutoff = time.time() - 86_400
        with self._connection() as connection:
            connection.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
            connection.execute("DELETE FROM rate_limits WHERE window_started < ?", (cutoff,))

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )"""
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    csrf_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
                )"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_sessions_expiry ON sessions(expires_at)"
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS rate_limits (
                    rate_key TEXT PRIMARY KEY,
                    window_started REAL NOT NULL,
                    attempts INTEGER NOT NULL
                )"""
            )

    def _connection(self):
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        try:
            self.database_path.chmod(0o600)
        except OSError:
            pass
        return _SQLiteConnection(connection)


class _SQLiteConnection:
    """Small context manager that commits or rolls back and always closes SQLite."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def __enter__(self) -> sqlite3.Connection:
        return self.connection

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        try:
            if exc_type is None:
                self.connection.commit()
            else:
                self.connection.rollback()
        finally:
            self.connection.close()
        return False


def hash_password(password: str) -> str:
    """Hash a password with Argon2id and a per-password random salt."""
    return _PASSWORD_HASHER.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Safely verify an Argon2id hash."""
    try:
        return _PASSWORD_HASHER.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
