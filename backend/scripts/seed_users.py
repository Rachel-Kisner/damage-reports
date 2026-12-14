import json
import secrets
from pathlib import Path
from typing import TypedDict

from backend.app import database
from backend.app.domains.users.service import hash_password
from backend.app.services import settlement_service  # SPRINT 3 - NEW


class SeedUser(TypedDict):
    fullName: str
    username: str
    password: str


PREDEFINED_IDENTITIES = (
    ("Damage Reports Demo User 1", "demo-user-1", "MINISTRY"),
    ("Damage Reports Demo User 2", "demo-user-2", "MUNICIPALITY"),
    ("Damage Reports Demo User 3", "demo-user-3", "APPRAISER"),
    # SPRINT 3 - NEW: more municipalities, one per settlement
    ("Damage Reports Demo User 4", "demo-user-4", "MUNICIPALITY"),
    ("Damage Reports Demo User 5", "demo-user-5", "MUNICIPALITY"),
)
# SPRINT 3 - NEW: credentials files written before users 4-5 existed hold only
# these users; the missing users are added to such a file (existing passwords
# are kept).
LEGACY_USERNAMES = frozenset({"demo-user-1", "demo-user-2", "demo-user-3"})
# SPRINT 3 - NEW: the settlement (area of responsibility) of every
# MUNICIPALITY seed user. To add another municipality, add its user to
# PREDEFINED_IDENTITIES and map its username to a settlement name here.
MUNICIPALITY_SETTLEMENT_NAMES = {
    "demo-user-2": "ירושלים",
    "demo-user-4": "צפת",  # SPRINT 3 - NEW
    "demo-user-5": "טבריה",  # SPRINT 3 - NEW
}
CREDENTIALS_PATH = (
    Path(__file__).resolve().parents[1] / "seeded-user-credentials.local"
)


def _read_credentials() -> list[SeedUser]:
    try:
        contents = CREDENTIALS_PATH.read_text(encoding="utf-8")
        users = json.loads(contents)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(
            "The predefined-user credentials file must contain valid UTF-8 JSON"
        ) from exc

    if not isinstance(users, list):
        raise ValueError(
            "The predefined-user credentials file must contain a list of users"
        )

    users_by_username: dict[str, SeedUser] = {}
    for user in users:
        if not isinstance(user, dict) or set(user) != {
            "fullName",
            "username",
            "password",
        }:
            raise ValueError(
                "Each credentials entry must contain fullName, username, "
                "and password only"
            )

        full_name = user["fullName"]
        username = user["username"]
        password = user["password"]
        if not all(
            isinstance(value, str) and value.strip()
            for value in (full_name, username, password)
        ):
            raise ValueError(
                "Each credentials entry must contain non-empty strings"
            )
        if username in users_by_username:
            raise ValueError("The credentials file contains duplicate users")

        users_by_username[username] = {
            "fullName": full_name,
            "username": username,
            "password": password,
        }

    expected_usernames = {
        username for _, username, _ in PREDEFINED_IDENTITIES
    }
    # SPRINT 3 - CHANGE: an older file with only the legacy users is accepted
    if set(users_by_username) not in (expected_usernames, LEGACY_USERNAMES):
        raise ValueError(
            "The credentials file must contain exactly the expected users"
        )

    validated_users: list[SeedUser] = []
    for expected_name, expected_username, _ in PREDEFINED_IDENTITIES:
        user = users_by_username.get(expected_username)
        if user is None:
            continue
        if user["fullName"] != expected_name:
            raise ValueError(
                "A credentials entry does not match the expected user identity"
            )
        validated_users.append(user)

    return validated_users


def _new_user(full_name: str, username: str) -> SeedUser:
    return {
        "fullName": full_name,
        "username": username,
        "password": secrets.token_urlsafe(32),
    }


def _credentials_file_contents(users: list[SeedUser]) -> str:
    return json.dumps(users, ensure_ascii=False, indent=2) + "\n"


# SPRINT 3 - NEW: add the users that a legacy credentials file is missing.
def _complete_credentials(users: list[SeedUser]) -> list[SeedUser]:
    present = {user["username"] for user in users}
    if len(present) == len(PREDEFINED_IDENTITIES):
        return users

    by_username = {user["username"]: user for user in users}
    completed = [
        by_username.get(username) or _new_user(full_name, username)
        for full_name, username, _ in PREDEFINED_IDENTITIES
    ]
    temporary_path = CREDENTIALS_PATH.with_name(
        CREDENTIALS_PATH.name + ".tmp"
    )
    with temporary_path.open("w", encoding="utf-8", newline="\n") as file:
        file.write(_credentials_file_contents(completed))
    temporary_path.replace(CREDENTIALS_PATH)
    return completed


def _configured_users() -> list[SeedUser]:
    if CREDENTIALS_PATH.exists():
        return _complete_credentials(_read_credentials())

    users = [
        _new_user(full_name, username)
        for full_name, username, _ in PREDEFINED_IDENTITIES
    ]
    contents = _credentials_file_contents(users)

    try:
        with CREDENTIALS_PATH.open("x", encoding="utf-8", newline="\n") as file:
            file.write(contents)
    except FileExistsError:
        return _complete_credentials(_read_credentials())

    return users


def seed_users() -> int:
    users = _configured_users()
    roles_by_username = {
        username: role
        for _, username, role in PREDEFINED_IDENTITIES
    }
    prepared_users = [
        (
            user["fullName"],
            user["username"],
            hash_password(user["password"]),
            roles_by_username[user["username"]],
            # SPRINT 3 - NEW: None for users that are not municipalities
            MUNICIPALITY_SETTLEMENT_NAMES.get(user["username"]),
        )
        for user in users
    ]

    connection = database.get_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        settlement_service.seed_default_settlements(connection)  # SPRINT 3 - NEW
        existing_usernames = {
            row[0]
            for row in connection.execute(
                "SELECT username FROM User WHERE username IN ("
                + ", ".join("?" for _ in PREDEFINED_IDENTITIES)
                + ")",
                tuple(username for _, username, _ in PREDEFINED_IDENTITIES),
            )
        }
        connection.executemany(
            """
            INSERT INTO User (
                fullName, username, passwordHash, role, settlementId
            )
            VALUES (
                ?, ?, ?, ?, (SELECT id FROM Settlement WHERE name = ?)
            )
            ON CONFLICT (username) DO UPDATE SET
                role = excluded.role,
                settlementId = excluded.settlementId
            """,
            prepared_users,
        )
        connection.commit()
        return len(PREDEFINED_IDENTITIES) - len(existing_usernames)
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()


def main() -> None:
    inserted = seed_users()
    existing = len(PREDEFINED_IDENTITIES) - inserted
    print(
        f"Seeded {inserted} predefined user(s); "
        f"{existing} already existed."
    )


if __name__ == "__main__":
    main()
