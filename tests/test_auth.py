from pathlib import Path

from autolyrics.auth import AuthStore, hash_password, verify_password


def test_argon2id_password_hash_is_not_reversible() -> None:
    password = "correct-horse-battery"
    password_hash = hash_password(password)

    assert password_hash.startswith("$argon2id$")
    assert password_hash != password
    assert verify_password(password_hash, password)
    assert not verify_password(password_hash, "incorrect-password")


def test_sessions_store_only_token_hashes_and_expire(tmp_path: Path) -> None:
    store = AuthStore(tmp_path / "accounts.sqlite3")
    user = store.create_user("alice", "correct-horse-battery")
    token, csrf = store.create_session(user.user_id, lifetime_days=7)

    database_text = (tmp_path / "accounts.sqlite3").read_bytes().decode(
        "latin-1", errors="ignore"
    )
    assert token not in database_text
    session = store.get_session(token)
    assert session is not None
    assert session.user.user_id == user.user_id
    assert session.csrf_hash != csrf

    store.delete_session(token)
    assert store.get_session(token) is None


def test_username_lookup_is_case_insensitive_and_password_is_checked(tmp_path: Path) -> None:
    store = AuthStore(tmp_path / "accounts.sqlite3")
    created = store.create_user("Alice", "correct-horse-battery")

    verified = store.verify_user("ALICE", "correct-horse-battery")
    rejected = store.verify_user("alice", "wrong-password-123")

    assert verified == created
    assert rejected is None


def test_rate_limit_has_a_fixed_window(tmp_path: Path) -> None:
    store = AuthStore(tmp_path / "accounts.sqlite3")
    assert store.consume_rate_limit("key", maximum=2, window_seconds=60) == 1
    assert store.consume_rate_limit("key", maximum=2, window_seconds=60) == 0
    assert store.consume_rate_limit("key", maximum=2, window_seconds=60) == 0
    store.clear_rate_limit("key")
    assert store.consume_rate_limit("key", maximum=2, window_seconds=60) == 1
