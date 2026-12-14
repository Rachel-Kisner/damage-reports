from pydantic import BaseModel


class LocalAuthorityApprovalCreate(BaseModel):
    waterSupplyOperational: bool
    electricitySupplyOperational: bool
    accessRoadsOpen: bool
    environmentalHazardsCleared: bool
    comments: str
    authorityApproved: bool


class LocalAuthorityApprovalResponse(LocalAuthorityApprovalCreate):
    buildingId: int
