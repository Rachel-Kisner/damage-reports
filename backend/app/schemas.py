from typing import Literal, Optional

from pydantic import BaseModel, validator

from .domains.assessments.schemas import (
    AppraiserAssessmentCreate as AppraiserAssessmentCreate,
    AppraiserAssessmentResponse as AppraiserAssessmentResponse,
)
from .domains.buildings.schemas import (
    BudgetRequestResponse as BudgetRequestResponse,
    DamageReportCreate as DamageReportCreate,
    DamageReportReadinessUpdate as DamageReportReadinessUpdate,
    DamageReportResponse as DamageReportResponse,
    FamilyEmailUpdate as FamilyEmailUpdate,
    ReportStatus as ReportStatus,
    ReturnHomePackageJobCreate as ReturnHomePackageJobCreate,
    ReturnHomePackageJobCreatedResponse as ReturnHomePackageJobCreatedResponse,
    ReturnHomePackageJobResultResponse as ReturnHomePackageJobResultResponse,
    ReturnHomePackageJobStatusResponse as ReturnHomePackageJobStatusResponse,
)
from .domains.municipal_approvals.schemas import (
    LocalAuthorityApprovalCreate as LocalAuthorityApprovalCreate,
    LocalAuthorityApprovalResponse as LocalAuthorityApprovalResponse,
)


class NotificationSendRequest(BaseModel):
    buildingId: int
    idempotencyKey: str
    email: str
    subject: str
    body: str

    @validator("idempotencyKey")
    def idempotency_key_must_match_building_id(
        cls, value: str, values: dict[str, object]
    ) -> str:
        building_id = values.get("buildingId")
        if building_id is not None and value != str(building_id):
            raise ValueError("must match buildingId")
        return value


class NotificationSendResponse(BaseModel):
    status: Literal["SENT", "ALREADY_SENT", "FAILED"]
    messageId: str


class NotificationRecordResponse(BaseModel):
    messageId: str
    buildingId: int
    idempotencyKey: str
    buildingAddress: Optional[str]
    email: str
    subject: str
    date: str
    time: str
    status: Literal["SENT", "FAILED"]


class NotificationModeUpdate(BaseModel):
    mode: str


class NotificationModeResponse(BaseModel):
    mode: str
