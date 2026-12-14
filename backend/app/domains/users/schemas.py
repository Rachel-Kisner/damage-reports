from enum import Enum

from pydantic import BaseModel


class UserRole(str, Enum):
    MINISTRY = "MINISTRY"
    MUNICIPALITY = "MUNICIPALITY"
    APPRAISER = "APPRAISER"


class LoginRequest(BaseModel):
    username: str
    password: str


class UserResponse(BaseModel):
    id: int
    fullName: str
    username: str
    role: UserRole | None
