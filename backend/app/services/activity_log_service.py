import json
import sqlite3

from ..domains.users.service import AuthenticatedUser


def record_activity(
    connection: sqlite3.Connection,
    *,
    user: AuthenticatedUser,
    action: str,
    entity_type: str,
    entity_id: int,
    details: dict[str, object] | None = None,
) -> None:
    details_json = (
        None
        if details is None
        else json.dumps(details, separators=(",", ":"), sort_keys=True)
    )
    connection.execute(
        """
        INSERT INTO ActivityLog (
            userId, userName, action, entityType, entityId, details
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            user.id,
            user.full_name,
            action,
            entity_type,
            entity_id,
            details_json,
        ),
    )
