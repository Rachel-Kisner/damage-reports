# SPRINT 3 - NEW FILE: decides whether a user may work on a given building.
#
# Rule (the single place where it lives):
#   * MUNICIPALITY users may only touch buildings whose settlementId equals
#     their own settlementId. A MUNICIPALITY user with no settlement can touch
#     nothing (fail closed).
#   * MINISTRY and APPRAISER users (and users with no role, exactly as before)
#     are not limited by settlement.
from collections.abc import Iterable

from ..database import get_connection
from ..domains.users.schemas import UserRole
from ..domains.users.service import AuthenticatedUser


class BuildingNotFoundError(Exception):
    pass


class SettlementNotAssignedError(Exception):
    pass


class BuildingOutsideAreaError(Exception):
    pass


def is_settlement_restricted(user: AuthenticatedUser) -> bool:
    return user.role == UserRole.MUNICIPALITY


def can_access_settlement(
    user: AuthenticatedUser,
    building_settlement_id: int | None,
) -> bool:
    if not is_settlement_restricted(user):
        return True
    return (
        user.settlement_id is not None
        and building_settlement_id == user.settlement_id
    )


def ensure_building_access(user: AuthenticatedUser, building_id: int) -> None:
    connection = get_connection()
    try:
        row = connection.execute(
            "SELECT settlementId FROM DamageReport WHERE id = ?",
            (building_id,),
        ).fetchone()
    finally:
        connection.close()

    if row is None:
        raise BuildingNotFoundError
    if not is_settlement_restricted(user):
        return
    if user.settlement_id is None:
        raise SettlementNotAssignedError
    if row[0] != user.settlement_id:
        raise BuildingOutsideAreaError


def _settlements_by_building(
    building_ids: Iterable[int],
) -> dict[int, int | None]:
    unique_ids = tuple(dict.fromkeys(building_ids))
    if not unique_ids:
        return {}
    placeholders = ", ".join("?" for _ in unique_ids)
    connection = get_connection()
    try:
        rows = connection.execute(
            f"SELECT id, settlementId FROM DamageReport "
            f"WHERE id IN ({placeholders})",
            unique_ids,
        ).fetchall()
    finally:
        connection.close()
    return {row[0]: row[1] for row in rows}


def ensure_buildings_access(
    user: AuthenticatedUser,
    building_ids: Iterable[int],
) -> None:
    """Bulk version. IDs that do not exist are ignored here; the caller keeps
    its own "not found" handling for them."""
    if not is_settlement_restricted(user):
        return
    if user.settlement_id is None:
        raise SettlementNotAssignedError
    settlements = _settlements_by_building(building_ids)
    if any(
        settlement_id != user.settlement_id
        for settlement_id in settlements.values()
    ):
        raise BuildingOutsideAreaError


def accessible_building_ids(
    user: AuthenticatedUser,
    building_ids: Iterable[int],
) -> set[int]:
    settlements = _settlements_by_building(building_ids)
    return {
        building_id
        for building_id, settlement_id in settlements.items()
        if can_access_settlement(user, settlement_id)
    }
