from enum import Enum
import re
from typing import Optional

from pydantic import BaseModel, validator


_FAMILY_EMAIL_PATTERN = re.compile(
    r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+"
    r"(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)


def _validate_family_email(value: Optional[str]) -> Optional[str]:
    if value is None:
        return value

    normalized_value = value.strip()
    if (
        len(normalized_value) > 254
        or not _FAMILY_EMAIL_PATTERN.fullmatch(normalized_value)
    ):
        raise ValueError("must be a valid email address")
    return normalized_value


class ReportStatus(str, Enum):
    WAITING_FOR_VALIDATION = "WAITING_FOR_VALIDATION"
    NEW = "NEW"
    IN_REVIEW = "IN_REVIEW"
    # Return-home package sprint: the rehabilitation statuses
    IN_REHABILITATION = "IN_REHABILITATION"  # מבנה בתהליך שיקום
    REHABILITATION_COMPLETED = "REHABILITATION_COMPLETED"  # תהליך שיקום הסתיים


class DamageReportCreate(BaseModel):
    reporterName: str
    familyEmail: str
    address: str
    damageType: str
    description: str
    # SPRINT 3 - NEW: optional. MUNICIPALITY users always get their own
    # settlement; for others it is taken from here or from the address city.
    settlementId: Optional[int] = None

    @validator("reporterName", "address")
    def fields_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty or contain only whitespace")
        return value

    @validator("familyEmail")
    def family_email_must_be_valid(
        cls, value: Optional[str]
    ) -> Optional[str]:
        return _validate_family_email(value)


class FamilyEmailUpdate(BaseModel):
    familyEmail: str

    @validator("familyEmail")
    def family_email_must_be_valid(
        cls, value: Optional[str]
    ) -> Optional[str]:
        return _validate_family_email(value)

    class Config:
        extra = "forbid"


class DamageReportReadinessUpdate(BaseModel):
    hasDamagePhotos: Optional[bool] = None
    hasEngineerReport: Optional[bool] = None
    eligibilityChecked: Optional[bool] = None
    apartmentCount: int
    hasSocialApproval: Optional[bool] = None


class DamageReportResponse(DamageReportCreate):
    id: int
    familyEmail: Optional[str] = None
    returnHomePackageUrl: Optional[str] = None
    status: ReportStatus
    hasDamagePhotos: bool
    hasEngineerReport: bool
    eligibilityChecked: bool
    apartmentCount: int
    hasSocialApproval: bool
    rehabilitationReady: bool
    workQueueReady: bool
    socialApprovalRequired: bool
    canOpenBudgetRequest: bool
    readyForBudgetRelease: bool
    budgetRequestExists: bool
    returnHomePackageEligible: bool
    appraiserAssessmentExists: bool
    localAuthorityApprovalExists: bool
    communityOpeningEligible: bool
    awaitingAppraiserAssessment: bool
    awaitingLocalAuthorityApproval: bool
    hasOtherCommunityOpeningBlockers: bool
    city: Optional[str]


class BudgetRequestResponse(BaseModel):
    id: int
    buildingId: int
    createdAt: str


class BuildingActivityResponse(BaseModel):
    id: int
    userId: int
    userName: str
    action: str
    entityType: str
    entityId: int
    timestamp: str
    details: dict[str, object] | None = None


class ReturnHomePackageJobCreate(BaseModel):
    buildingIds: list[int]

    @validator("buildingIds")
    def building_ids_must_be_valid(cls, value: list[int]) -> list[int]:
        if not value:
            raise ValueError("at least one building ID is required")
        if any(building_id <= 0 for building_id in value):
            raise ValueError("building IDs must be positive")
        if len(set(value)) != len(value):
            raise ValueError("building IDs must be unique")
        return value

    # SETTLEMENT PROCESSES - NEW: sent only by "generate for the whole
    # settlement"; when present, the run is recorded as a SettlementProcess.
    settlementName: Optional[str] = None

    @validator("settlementName")
    def settlement_name_must_be_valid(
        cls, value: Optional[str]
    ) -> Optional[str]:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("settlementName must not be empty")
        if len(value) > 200:
            raise ValueError("settlementName is too long")
        return value


class ReturnHomePackageJobCreatedResponse(BaseModel):
    jobId: str
    status: str


class ReturnHomePackageJobResultResponse(BaseModel):
    buildingId: int
    outcome: str
    failureReason: Optional[str] = None
    documentUrl: Optional[str] = None


class ReturnHomePackageJobStatusResponse(BaseModel):
    jobId: str
    status: str
    total: int
    processed: int
    succeeded: int
    failed: int
    skipped: int
    results: list[ReturnHomePackageJobResultResponse]
