from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.rbac import AuthAuditLog, Membership, Role, RolePermission, Session as AuthSession, Tenant, User, get_user_permissions


_PASSWORD_HASHER = PasswordHasher()


@dataclass
class AuthContext:
    user_id: UUID
    tenant_id: UUID
    role: str
    session_id: UUID
    display_name: str
    email: str
    tenant_name: str
    expires_at: datetime
    permissions: dict[str, list[str]]


def utcnow() -> datetime:
    return datetime.utcnow()


def hash_password(password: str) -> str:
    return _PASSWORD_HASHER.hash(password)


def verify_password(hashed_password: str, password: str) -> bool:
    try:
        return _PASSWORD_HASHER.verify(hashed_password, password)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def create_access_token(payload: dict[str, Any], expires_in_seconds: int | None = None) -> str:
    exp = utcnow() + timedelta(seconds=expires_in_seconds or settings.auth_access_ttl_seconds)
    body = {
        **payload,
        'exp': int(exp.timestamp()),
        'iat': int(utcnow().timestamp())
    }
    return jwt.encode(body, settings.auth_jwt_secret, algorithm=settings.auth_jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    return jwt.decode(token, settings.auth_jwt_secret, algorithms=[settings.auth_jwt_algorithm])


def generate_opaque_token() -> str:
    return secrets.token_urlsafe(48)


def create_auth_session(
    db: Session,
    *,
    user_id: UUID,
    tenant_id: UUID,
    user_agent: str | None,
    ip_address: str | None
) -> tuple[AuthSession, str, str]:
    session_token = generate_opaque_token()
    refresh_token = generate_opaque_token()
    auth_session = AuthSession(
        user_id=user_id,
        tenant_id=tenant_id,
        token=session_token,
        refresh_token_hash=hash_refresh_token(refresh_token),
        user_agent=user_agent,
        ip_address=ip_address,
        expires_at=utcnow() + timedelta(seconds=settings.auth_access_ttl_seconds),
        refresh_expires_at=utcnow() + timedelta(seconds=settings.auth_refresh_ttl_seconds),
        last_seen_at=utcnow()
    )
    db.add(auth_session)
    db.flush()
    return auth_session, session_token, refresh_token


def issue_access_token_for_session(
    *,
    user: User,
    tenant: Tenant,
    membership: Membership,
    auth_session: AuthSession
) -> str:
    payload = {
        'uid': str(user.id),
        'tid': str(tenant.id),
        'role': membership.role,
        'sid': str(auth_session.id),
        'email': user.email,
        'name': user.display_name,
        'tenant_name': tenant.name
    }
    return create_access_token(payload)


def get_membership(db: Session, *, user_id: UUID, tenant_id: UUID) -> Membership | None:
    return db.scalar(
        select(Membership).where(
            Membership.user_id == user_id,
            Membership.tenant_id == tenant_id
        )
    )


def resolve_default_membership(db: Session, *, user_id: UUID) -> Membership | None:
    membership = db.scalar(
        select(Membership).where(
            Membership.user_id == user_id,
            Membership.is_default == True  # noqa: E712
        )
    )
    if membership:
        return membership
    return db.scalar(
        select(Membership).where(Membership.user_id == user_id).order_by(Membership.joined_at.asc())
    )


def permissions_for_role(db: Session, *, role: str, tenant_id: UUID) -> dict[str, list[str]]:
    default = get_user_permissions(role)
    permissions: dict[str, list[str]] = {key: list(value) for key, value in default.items()}

    custom_role = db.scalar(
        select(Role).where(
            Role.tenant_id == tenant_id,
            Role.name == role
        )
    )
    if custom_role is None:
        return permissions

    role_rows = db.scalars(select(RolePermission).where(RolePermission.role_id == custom_role.id)).all()
    if role_rows:
        for item in role_rows:
            try:
                actions = json.loads(item.actions) if item.actions else []
            except Exception:
                actions = []
            merged = set(permissions.get(item.resource, []))
            for action in actions:
                merged.add(str(action))
            permissions[item.resource] = sorted(merged)
        return permissions

    # Fallback to permissions JSON payload on role table.
    try:
        payload = json.loads(custom_role.permissions or '{}')
    except Exception:
        payload = {}
    if isinstance(payload, dict):
        for resource, actions in payload.items():
            merged = set(permissions.get(str(resource), []))
            if isinstance(actions, list):
                for action in actions:
                    merged.add(str(action))
            permissions[str(resource)] = sorted(merged)
    return permissions


def find_session_by_refresh_token(db: Session, refresh_token: str) -> AuthSession | None:
    return db.scalar(
        select(AuthSession).where(
            AuthSession.refresh_token_hash == hash_refresh_token(refresh_token),
            AuthSession.revoked_at.is_(None)
        )
    )


def revoke_session(db: Session, auth_session: AuthSession) -> None:
    auth_session.revoked_at = utcnow()
    auth_session.last_seen_at = utcnow()
    db.flush()


def revoke_all_sessions(db: Session, *, user_id: UUID, tenant_id: UUID) -> int:
    sessions = db.scalars(
        select(AuthSession).where(
            AuthSession.user_id == user_id,
            AuthSession.tenant_id == tenant_id,
            AuthSession.revoked_at.is_(None)
        )
    ).all()
    for item in sessions:
        item.revoked_at = utcnow()
        item.last_seen_at = utcnow()
    db.flush()
    return len(sessions)


def log_auth_event(
    db: Session,
    *,
    event_type: str,
    status: str = 'SUCCESS',
    user_id: UUID | None = None,
    tenant_id: UUID | None = None,
    message: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    payload: dict[str, Any] | None = None
) -> None:
    db.add(
        AuthAuditLog(
            user_id=user_id,
            tenant_id=tenant_id,
            event_type=event_type,
            status=status,
            message=message,
            ip_address=ip_address,
            user_agent=user_agent,
            payload=payload or {}
        )
    )
    db.flush()


def serialize_permissions(perms: dict[str, list[str]]) -> str:
    return json.dumps(perms, ensure_ascii=False)
