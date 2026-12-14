# SPRINT 3 - NEW FILE: reference data and helpers for settlements (yeshuvim).
import sqlite3

# The settlements that exist out of the box. Add more names here (or insert
# rows into the Settlement table) when more municipalities join the system.
DEFAULT_SETTLEMENT_NAMES = ("ירושלים", "צפת", "טבריה")


def city_from_address(address: str) -> str:
    """Same rule used for the `city` field: the text after the last comma."""
    return address.rsplit(",", 1)[-1].strip()


def seed_default_settlements(connection: sqlite3.Connection) -> None:
    connection.executemany(
        "INSERT OR IGNORE INTO Settlement (name) VALUES (?)",
        [(name,) for name in DEFAULT_SETTLEMENT_NAMES],
    )


def find_settlement_id_by_name(
    connection: sqlite3.Connection,
    name: str,
) -> int | None:
    row = connection.execute(
        "SELECT id FROM Settlement WHERE name = ?",
        (name,),
    ).fetchone()
    return None if row is None else row[0]


def settlement_exists(
    connection: sqlite3.Connection,
    settlement_id: int,
) -> bool:
    return (
        connection.execute(
            "SELECT 1 FROM Settlement WHERE id = ?",
            (settlement_id,),
        ).fetchone()
        is not None
    )


def backfill_building_settlements(connection: sqlite3.Connection) -> None:
    """Assign a settlement to existing buildings that have none yet.

    The match is made on the city written at the end of the address. Buildings
    whose city does not match a known settlement stay unassigned (NULL): they
    stay visible to MINISTRY and APPRAISER users and hidden from every
    MUNICIPALITY user until a settlement is set for them.
    """
    settlement_ids = {
        name: settlement_id
        for settlement_id, name in connection.execute(
            "SELECT id, name FROM Settlement"
        )
    }
    unassigned = connection.execute(
        "SELECT id, address FROM DamageReport WHERE settlementId IS NULL"
    ).fetchall()
    for building_id, address in unassigned:
        settlement_id = settlement_ids.get(city_from_address(address))
        if settlement_id is not None:
            connection.execute(
                "UPDATE DamageReport SET settlementId = ? WHERE id = ?",
                (settlement_id, building_id),
            )
