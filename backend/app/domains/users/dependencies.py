from collections.abc import Callable

from fastapi import Depends, HTTPException, Request

# SPRINT 3 - NEW: area-of-responsibility checks live in this service.
from ...services import building_access_service
from .schemas import UserRole
from .service import (
    AuthenticatedUser,
    SESSION_COOKIE_NAME,
    get_session_user,
)


def get_current_user(request: Request) -> AuthenticatedUser:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if token is None:
        raise HTTPException(status_code=401, detail="Not authenticated")

    user = get_session_user(token)
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


def require_roles(
    *allowed_roles: UserRole,
) -> Callable[..., AuthenticatedUser]:
    def dependency(
        current_user: AuthenticatedUser = Depends(get_current_user),
    ) -> AuthenticatedUser:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=403,
                detail="Your assigned role is not permitted to perform this operation",
            )
        return current_user

    return dependency


# ---------------------------------------------------------------------------
# SPRINT 3 - NEW: area-of-responsibility (settlement) enforcement.
# These extend the existing role mechanism; `require_roles` is unchanged.
# ---------------------------------------------------------------------------
OUTSIDE_AREA_DETAIL = (
    "This building is outside your area of responsibility"
)
NO_SETTLEMENT_DETAIL = "No settlement is assigned to your account"


def _raise_access_error(
    error: Exception,
    not_found_detail: str = "Building not found",
) -> None:
    if isinstance(error, building_access_service.BuildingNotFoundError):
        raise HTTPException(status_code=404, detail=not_found_detail)
    if isinstance(error, building_access_service.SettlementNotAssignedError):
        raise HTTPException(status_code=403, detail=NO_SETTLEMENT_DETAIL)
    if isinstance(error, building_access_service.BuildingOutsideAreaError):
        raise HTTPException(status_code=403, detail=OUTSIDE_AREA_DETAIL)
    raise error


def ensure_building_access(
    current_user: AuthenticatedUser,
    building_id: int,
    *,
    not_found_detail: str = "Building not found",
) -> None:
    """404 if the building does not exist, 403 if it is outside the user's
    area of responsibility. Call it BEFORE reading or writing anything."""
    try:
        building_access_service.ensure_building_access(
            current_user, building_id
        )
    except (
        building_access_service.BuildingNotFoundError,
        building_access_service.SettlementNotAssignedError,
        building_access_service.BuildingOutsideAreaError,
    ) as error:
        _raise_access_error(error, not_found_detail)


def ensure_buildings_access(
    current_user: AuthenticatedUser,
    building_ids: list[int],
) -> None:
    try:
        building_access_service.ensure_buildings_access(
            current_user, building_ids
        )
    except (
        building_access_service.SettlementNotAssignedError,
        building_access_service.BuildingOutsideAreaError,
    ) as error:
        _raise_access_error(error)
