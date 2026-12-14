import os
import unittest
from typing import Any

TEST_USERNAME = "sprint-test-user"
TEST_PASSWORD = "sprint-test-password"
_TEST_PASSWORD_HASH: str | None = None


async def authenticate_test_client(
    test_case: unittest.TestCase,
    client: Any,
    database: Any,
    *,
    role: str = "MINISTRY",
) -> Any:
    global _TEST_PASSWORD_HASH

    from backend.app.domains.users.service import (
        SESSION_COOKIE_NAME,
        get_session_user,
        hash_password,
    )

    previous_value = os.environ.get("AUTH_COOKIE_SECURE")
    test_case.addCleanup(_restore_cookie_setting, previous_value)
    os.environ["AUTH_COOKIE_SECURE"] = "false"

    connection = database.get_connection()
    try:
        existing_user = connection.execute(
            "SELECT id FROM User WHERE username = ?",
            (TEST_USERNAME,),
        ).fetchone()
        if existing_user is None:
            if _TEST_PASSWORD_HASH is None:
                _TEST_PASSWORD_HASH = hash_password(TEST_PASSWORD)
            connection.execute(
                """
                INSERT INTO User (fullName, username, passwordHash, role)
                VALUES (?, ?, ?, ?)
                """,
                (
                    "Sprint Test User",
                    TEST_USERNAME,
                    _TEST_PASSWORD_HASH,
                    role,
                ),
            )
        connection.commit()
    finally:
        connection.close()

    response = await client.post(
        "/auth/login",
        json={"username": TEST_USERNAME, "password": TEST_PASSWORD},
    )
    test_case.assertEqual(response.status_code, 200)
    token = client.cookies.get(SESSION_COOKIE_NAME)
    test_case.assertIsNotNone(token)
    user = get_session_user(token)
    test_case.assertIsNotNone(user)
    return user


def _restore_cookie_setting(previous_value: str | None) -> None:
    if previous_value is None:
        os.environ.pop("AUTH_COOKIE_SECURE", None)
    else:
        os.environ["AUTH_COOKIE_SECURE"] = previous_value
