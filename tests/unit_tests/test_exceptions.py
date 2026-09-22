from sqlalchemy.exc import IntegrityError

from fast_domain.exceptions import is_unique_violation


def test_is_unique_violation_recognizes_sqlite_message():
    exc = IntegrityError(
        "INSERT INTO users (email) VALUES (?)",
        {"email": "user@example.com"},
        Exception("UNIQUE constraint failed: users.email"),
    )

    assert is_unique_violation(exc)


def test_is_unique_violation_recognizes_postgresql_message():
    exc = IntegrityError(
        "INSERT INTO users (email) VALUES (%(email)s)",
        {"email": "user@example.com"},
        Exception("duplicate key value violates unique constraint users_email_key"),
    )

    assert is_unique_violation(exc)


def test_is_unique_violation_rejects_not_null_violation():
    exc = IntegrityError(
        "INSERT INTO users (email) VALUES (?)",
        {"email": None},
        Exception("NOT NULL constraint failed: users.email"),
    )

    assert not is_unique_violation(exc)


def test_is_unique_violation_falls_back_to_integrity_error_message_without_orig():
    exc = IntegrityError("UNIQUE constraint failed: users.email", {}, None)

    assert is_unique_violation(exc)
