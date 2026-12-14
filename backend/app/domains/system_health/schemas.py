# SYSTEM HEALTH - NEW FILE
from typing import Optional

from pydantic import BaseModel


class SettlementProcessesHealth(BaseModel):
    completed: int
    processing: int


class NotificationsHealth(BaseModel):
    successful: int
    failed: int
    retryCount: int


class PerformanceHealth(BaseModel):
    # None while no settlement process has completed yet
    averageSettlementDurationSeconds: Optional[float] = None


class SystemHealthResponse(BaseModel):
    settlementProcesses: SettlementProcessesHealth
    notifications: NotificationsHealth
    performance: PerformanceHealth
