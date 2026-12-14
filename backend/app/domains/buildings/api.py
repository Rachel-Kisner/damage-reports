"""Public API of the Buildings domain for other domains.

Read only: other domains can check that a building exists, but cannot read
or change the building data directly.
"""
from ...database import get_connection


def building_exists(building_id: int) -> bool:
    connection = get_connection()
    try:
        return (
            connection.execute(
                "SELECT 1 FROM DamageReport WHERE id = ?",
                (building_id,),
            ).fetchone()
            is not None
        )
    finally:
        connection.close()
