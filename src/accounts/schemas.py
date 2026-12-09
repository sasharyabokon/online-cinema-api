from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from src.accounts.models import GenderEnum, UserGroupEnum


class UserRegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class UserLoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenPairResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshTokenRequest(BaseModel):
    refresh_token: str


class UserGroupResponse(BaseModel):
    id: int
    name: UserGroupEnum

    model_config = ConfigDict(from_attributes=True)


class UserProfileResponse(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    avatar: str | None = None
    gender: GenderEnum | None = None
    date_of_birth: date | None = None
    info: str | None = None

    model_config = ConfigDict(from_attributes=True)


class UserProfileUpdateRequest(BaseModel):
    first_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    avatar: str | None = Field(default=None, max_length=255)
    gender: GenderEnum | None = None
    date_of_birth: date | None = None
    info: str | None = None


class UserResponse(BaseModel):
    id: int
    email: EmailStr
    is_active: bool
    created_at: datetime
    group: UserGroupResponse
    profile: UserProfileResponse | None = None

    model_config = ConfigDict(from_attributes=True)
