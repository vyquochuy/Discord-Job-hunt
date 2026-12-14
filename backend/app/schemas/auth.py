import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, Field


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(
        ...,
        min_length=10,
        max_length=128,
        description="Mật khẩu tối thiểu 10 ký tự, tối đa 128 ký tự",
    )
    full_name: str = Field(..., min_length=1, max_length=255)


class UserLogin(BaseModel):
    email: EmailStr
    # Chặn payload khổng lồ đẩy chi phí Argon2id lên bất thường (DoS qua hashing).
    password: str = Field(..., min_length=1, max_length=128)


class UserResponse(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    is_active: bool
    is_superuser: bool
    candidate_id: Optional[uuid.UUID] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    refresh_token: Optional[str] = None
    user: UserResponse


class TokenRefreshRequest(BaseModel):
    refresh_token: str = Field(..., description="Refresh Token hợp lệ nhận được khi login/register")


class TokenRefreshResponse(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    refresh_token: str


class TokenLogoutRequest(BaseModel):
    refresh_token: Optional[str] = Field(None, description="Refresh Token cần thu hồi khi đăng xuất")



