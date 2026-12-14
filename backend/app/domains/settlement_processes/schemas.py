# SETTLEMENT PROCESSES - NEW FILE
from enum import Enum
from typing import Optional

from pydantic import BaseModel


class SettlementProcessStatus(str, Enum):
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"


class SettlementProcessResponse(BaseModel):
    id: int
    settlementName: str
    startedBy: str
    startedAt: str
    completedAt: Optional[str] = None
    status: SettlementProcessStatus
