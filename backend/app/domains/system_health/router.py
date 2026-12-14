# SYSTEM HEALTH - NEW FILE
from fastapi import APIRouter, Depends

from ..users.dependencies import get_current_user
from ..users.service import AuthenticatedUser
from .schemas import SystemHealthResponse
from . import service as system_health_service

router = APIRouter()


@router.get("/system-health", response_model=SystemHealthResponse)
def get_system_health(
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> dict[str, dict[str, object]]:
    return system_health_service.get_system_health()
