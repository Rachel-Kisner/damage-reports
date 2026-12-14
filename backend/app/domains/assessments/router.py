from fastapi import APIRouter, Depends, HTTPException

from ..users.dependencies import require_roles
from ..users.schemas import UserRole
from ..users.service import AuthenticatedUser
from .schemas import (
    AppraiserAssessmentCreate,
    AppraiserAssessmentResponse,
)
from . import service as appraiser_assessment_service
# Buildings data is read only through the Buildings domain API
from ..buildings.api import building_exists

router = APIRouter()


@router.get(
    "/buildings/{building_id}/appraiser-assessment",
    response_model=AppraiserAssessmentResponse | None,
    dependencies=[
        Depends(require_roles(UserRole.MINISTRY, UserRole.APPRAISER))
    ],
)
def get_appraiser_assessment(
    building_id: int,
) -> AppraiserAssessmentResponse | None:
    if not building_exists(building_id):
        raise HTTPException(status_code=404, detail="Building not found")

    return appraiser_assessment_service.get_assessment(building_id)


@router.put(
    "/buildings/{building_id}/appraiser-assessment",
    response_model=AppraiserAssessmentResponse,
)
def save_appraiser_assessment(
    building_id: int,
    assessment: AppraiserAssessmentCreate,
    current_user: AuthenticatedUser = Depends(
        require_roles(UserRole.MINISTRY, UserRole.APPRAISER)
    ),
) -> AppraiserAssessmentResponse:
    if not building_exists(building_id):
        raise HTTPException(status_code=404, detail="Building not found")

    return appraiser_assessment_service.save_assessment(
        building_id,
        assessment,
        current_user,
    )
