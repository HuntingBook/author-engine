from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    displayName: str = Field(min_length=1, max_length=80)
    useBearer: bool = False


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    useBearer: bool = False


class RefreshRequest(BaseModel):
    refreshToken: str | None = None
    useBearer: bool = False


class AdminResetPasswordRequest(BaseModel):
    userId: UUID
    newPassword: str = Field(min_length=8, max_length=128)


class TenantSessionResponse(BaseModel):
    tenantId: UUID
    tenantName: str
    role: Literal['owner', 'admin', 'editor', 'viewer']
    userId: UUID
    displayName: str
    email: EmailStr
    sessionToken: str | None = None
    refreshToken: str | None = None


class AuthSessionPayload(BaseModel):
    authenticated: bool
    tenantId: UUID
    tenantName: str
    role: str
    userId: UUID
    displayName: str
    email: EmailStr
    permissions: dict[str, list[str]]
    expiresAt: str


class LogoutResponse(BaseModel):
    status: str = 'ok'
