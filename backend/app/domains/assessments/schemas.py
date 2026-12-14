from datetime import date
from typing import Literal

from pydantic import BaseModel


class AppraiserAssessmentCreate(BaseModel):
    severity: Literal["MINOR", "MODERATE", "SEVERE"]
    comments: str
    inspectionDate: date
    followUpRequired: bool


class AppraiserAssessmentResponse(AppraiserAssessmentCreate):
    buildingId: int
