from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.service import decode_access_token, permissions_for_role
from app.db import session_dep
from app.rbac import Membership, Session as AuthSession, Tenant, User


@dataclass
class RequestActor:
    user_id: UUID
    tenant_id: UUID
    role: str
    session_id: UUID
    display_name: str
    email: str
    tenant_name: str
    permissions: dict[str, list[str]]
    expires_at: datetime


def _extract_access_token(request: Request) -> str | None:
    auth_header = request.headers.get('authorization') or ''
    if auth_header.lower().startswith('bearer '):
        return auth_header[7:].strip()
    cookie_token = request.cookies.get('access_token')
    if cookie_token:
        return cookie_token
    x_token = request.headers.get('x-session-token')
    if x_token:
        return x_token
    return None


def _resolve_actor(db: Session, request: Request) -> RequestActor:
    token = _extract_access_token(request)
    if not token:
        raise HTTPException(status_code=401, detail='未登录或会话已失效')

    try:
        payload = decode_access_token(token)
    except Exception:
        raise HTTPException(status_code=401, detail='登录态无效，请重新登录')

    user_id = UUID(str(payload.get('uid')))
    tenant_id = UUID(str(payload.get('tid')))
    session_id = UUID(str(payload.get('sid')))
    role = str(payload.get('role') or 'viewer')

    auth_session = db.scalar(select(AuthSession).where(AuthSession.id == session_id))
    if auth_session is None or auth_session.revoked_at is not None:
        raise HTTPException(status_code=401, detail='会话已失效，请重新登录')
    if auth_session.expires_at < datetime.utcnow():
        raise HTTPException(status_code=401, detail='会话已过期，请刷新或重新登录')

    user = db.scalar(select(User).where(User.id == user_id))
    tenant = db.scalar(select(Tenant).where(Tenant.id == tenant_id))
    membership = db.scalar(
        select(Membership).where(
            Membership.user_id == user_id,
            Membership.tenant_id == tenant_id
        )
    )
    if user is None or tenant is None or membership is None or not user.is_active or not tenant.is_active:
        raise HTTPException(status_code=403, detail='账号或租户不可用')

    permissions = permissions_for_role(db, role=membership.role, tenant_id=tenant_id)
    return RequestActor(
        user_id=user.id,
        tenant_id=tenant.id,
        role=membership.role,
        session_id=auth_session.id,
        display_name=user.display_name,
        email=user.email,
        tenant_name=tenant.name,
        permissions=permissions,
        expires_at=auth_session.expires_at
    )


def current_actor(
    request: Request,
    db: Session = Depends(session_dep)
) -> RequestActor:
    return _resolve_actor(db, request)


def optional_actor(
    request: Request,
    db: Session = Depends(session_dep)
) -> RequestActor | None:
    token = _extract_access_token(request)
    if not token:
        return None
    try:
        return _resolve_actor(db, request)
    except HTTPException:
        return None


def require_permission(
    resource: str,
    action: str,
    instance_resolver: Callable[[Session, RequestActor, dict[str, Any]], bool] | None = None
):
    def _dep(
        request: Request,
        actor: RequestActor = Depends(current_actor),
        db: Session = Depends(session_dep)
    ) -> RequestActor:
        actions = actor.permissions.get(resource, [])
        if action not in actions and '*' not in actions:
            raise HTTPException(
                status_code=403,
                detail={'permissionDeniedReason': '当前角色无权限执行该操作'}
            )
        if instance_resolver is not None:
            ok = instance_resolver(db, actor, request.path_params)
            if not ok:
                raise HTTPException(
                    status_code=403,
                    detail={'permissionDeniedReason': '当前资源未授权'}
                )
        return actor

    return _dep
