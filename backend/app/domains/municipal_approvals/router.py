from fastapi import APIRouter, Depends, HTTPException

from ..users.dependencies import (  # SPRINT 3 - CHANGE: added the helper
    ensure_building_access,
    require_roles,
)
from ..users.schemas import UserRole
from ..users.service import AuthenticatedUser
from .schemas import (
    LocalAuthorityApprovalCreate,
    LocalAuthorityApprovalResponse,
)
from . import service as local_authority_approval_service

router = APIRouter()


@router.get(
    "/buildings/{building_id}/local-authority-approval",
    response_model=LocalAuthorityApprovalResponse | None,
)
def get_local_authority_approval(
    building_id: int,
    # SPRINT 3 - CHANGE: the user is now injected (same roles as before)
    current_user: AuthenticatedUser = Depends(
        require_roles(UserRole.MINISTRY, UserRole.MUNICIPALITY)
    ),
) -> LocalAuthorityApprovalResponse | None:
    # SPRINT 3 - CHANGE: replaces the old "building_exists" check. 404 if the
    # building is missing, 403 if it is outside the user's settlement.
    ensure_building_access(current_user, building_id)

    return local_authority_approval_service.get_approval(building_id)


@router.put(
    "/buildings/{building_id}/local-authority-approval",
    response_model=LocalAuthorityApprovalResponse,
)
def save_local_authority_approval(
    building_id: int,
    approval: LocalAuthorityApprovalCreate,
    current_user: AuthenticatedUser = Depends(
        require_roles(UserRole.MINISTRY, UserRole.MUNICIPALITY)
    ),
) -> LocalAuthorityApprovalResponse:
    # SPRINT 3 - CHANGE: same check, done BEFORE anything is saved or logged.
    ensure_building_access(current_user, building_id)

    return local_authority_approval_service.save_approval(
        building_id,
        approval,
        current_user,
    )
