# SETTLEMENT PROCESSES - NEW FILE
from fastapi import APIRouter, Depends

from ..users.dependencies import get_current_user
from ..users.service import AuthenticatedUser
from .schemas import SettlementProcessResponse
from . import service as settlement_processes_service

router = APIRouter()


@router.get(
    "/settlement-processes",
    response_model=list[SettlementProcessResponse],
)
def get_settlement_processes(
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> list[dict[str, object]]:
    return settlement_processes_service.list_processes()
