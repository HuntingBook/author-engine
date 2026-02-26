from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base


class Tenant(Base):
    __tablename__ = 'tenants'

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), unique=True)
    slug: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    plan: Mapped[str] = mapped_column(String(40), default='free')
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class User(Base):
    __tablename__ = 'users'

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(255))
    password_hash: Mapped[str] = mapped_column(Text)
    avatar_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Membership(Base):
    __tablename__ = 'memberships'
    __table_args__ = (UniqueConstraint('user_id', 'tenant_id', name='uq_membership_user_tenant'),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('users.id', ondelete='CASCADE'), index=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('tenants.id', ondelete='CASCADE'), index=True)
    role: Mapped[str] = mapped_column(String(40), default='viewer')  # owner/admin/editor/viewer
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    joined_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Role(Base):
    __tablename__ = 'roles'
    __table_args__ = (UniqueConstraint('tenant_id', 'name', name='uq_role_tenant_name'),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('tenants.id', ondelete='CASCADE'), index=True)
    name: Mapped[str] = mapped_column(String(80))
    permissions: Mapped[str] = mapped_column(Text, default='{}')  # JSON string of resource:actions


class RolePermission(Base):
    __tablename__ = 'role_permissions'
    __table_args__ = (UniqueConstraint('role_id', 'resource', name='uq_role_permission_role_resource'),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    role_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('roles.id', ondelete='CASCADE'), index=True)
    resource: Mapped[str] = mapped_column(String(120))
    actions: Mapped[str] = mapped_column(Text, default='["read"]')  # JSON array


class Session(Base):
    __tablename__ = 'sessions'

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('users.id', ondelete='CASCADE'), index=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('tenants.id', ondelete='CASCADE'), index=True)
    token: Mapped[str] = mapped_column(Text, unique=True, index=True)
    refresh_token_hash: Mapped[str] = mapped_column(String(128), index=True)
    user_agent: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    refresh_expires_at: Mapped[datetime] = mapped_column(DateTime)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AuthAuditLog(Base):
    __tablename__ = 'auth_audit_logs'

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    tenant_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey('tenants.id', ondelete='SET NULL'), nullable=True, index=True)
    event_type: Mapped[str] = mapped_column(String(80), index=True)
    status: Mapped[str] = mapped_column(String(40), default='SUCCESS')
    message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


# Default permission matrix
ROLE_DEFAULTS = {
    'owner': {
        'studio': ['read', 'write', 'delete', 'admin'],
        'library': ['read', 'write', 'delete'],
        'production': ['read', 'write', 'delete', 'execute'],
        'export': ['read', 'write', 'delete'],
        'billing': ['read', 'write', 'admin'],
        'observability': ['read'],
        'settings': ['read', 'write', 'admin'],
        'users': ['read', 'write', 'delete', 'invite']
    },
    'admin': {
        'studio': ['read', 'write', 'delete'],
        'library': ['read', 'write', 'delete'],
        'production': ['read', 'write', 'delete', 'execute'],
        'export': ['read', 'write'],
        'billing': ['read', 'write'],
        'observability': ['read'],
        'settings': ['read', 'write'],
        'users': ['read', 'invite']
    },
    'editor': {
        'studio': ['read', 'write'],
        'library': ['read', 'write'],
        'production': ['read', 'write', 'execute'],
        'export': ['read', 'write'],
        'billing': ['read'],
        'observability': ['read'],
        'settings': ['read'],
        'users': ['read']
    },
    'viewer': {
        'studio': ['read'],
        'library': ['read'],
        'production': ['read'],
        'export': ['read', 'write'],
        'billing': ['read'],
        'observability': ['read'],
        'settings': [],
        'users': []
    }
}


def has_permission(role: str, resource: str, action: str) -> bool:
    """Check if a role has permission for a specific action on a resource."""
    perms = ROLE_DEFAULTS.get(role, {})
    actions = perms.get(resource, [])
    return action in actions


def get_user_permissions(role: str) -> dict:
    """Get all permissions for a role."""
    return ROLE_DEFAULTS.get(role, {})
