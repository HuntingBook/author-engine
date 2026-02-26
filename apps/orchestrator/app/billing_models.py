from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, Enum, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base


class BillingProvider(str, enum.Enum):
    STRIPE = 'stripe'
    ALIPAY = 'alipay'
    WECHAT = 'wechat'
    MANUAL = 'manual'


class BillingStatus(str, enum.Enum):
    PENDING = 'PENDING'
    ACTIVE = 'ACTIVE'
    PAST_DUE = 'PAST_DUE'
    CANCELED = 'CANCELED'
    FAILED = 'FAILED'


class BillingPlan(Base):
    __tablename__ = 'billing_plans'

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    price_monthly: Mapped[float] = mapped_column(Float, default=0)
    currency: Mapped[str] = mapped_column(String(10), default='USD')
    monthly_read_quota: Mapped[int] = mapped_column(Integer, default=200)
    monthly_generate_quota: Mapped[int] = mapped_column(Integer, default=60)
    features: Mapped[dict] = mapped_column(JSON, default=dict)
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class BillingSubscription(Base):
    __tablename__ = 'billing_subscriptions'
    __table_args__ = (
        UniqueConstraint('tenant_id', 'provider', name='uq_subscription_tenant_provider'),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('tenants.id', ondelete='CASCADE'), index=True)
    plan_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey('billing_plans.id', ondelete='SET NULL'), nullable=True, index=True)
    provider: Mapped[BillingProvider] = mapped_column(Enum(BillingProvider), default=BillingProvider.MANUAL)
    status: Mapped[BillingStatus] = mapped_column(Enum(BillingStatus), default=BillingStatus.PENDING, index=True)
    external_subscription_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    current_period_start: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cancel_at_period_end: Mapped[bool] = mapped_column(default=False)
    metadata_json: Mapped[dict] = mapped_column('metadata', JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class BillingTransaction(Base):
    __tablename__ = 'billing_transactions'
    __table_args__ = (
        UniqueConstraint('provider', 'external_transaction_id', name='uq_billing_tx_provider_external'),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('tenants.id', ondelete='CASCADE'), index=True)
    provider: Mapped[BillingProvider] = mapped_column(Enum(BillingProvider), index=True)
    external_transaction_id: Mapped[str] = mapped_column(String(255), index=True)
    status: Mapped[BillingStatus] = mapped_column(Enum(BillingStatus), default=BillingStatus.PENDING, index=True)
    amount: Mapped[float] = mapped_column(Float, default=0)
    currency: Mapped[str] = mapped_column(String(10), default='USD')
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class BillingProviderAccount(Base):
    __tablename__ = 'billing_provider_accounts'
    __table_args__ = (
        UniqueConstraint('tenant_id', 'provider', name='uq_provider_account_tenant_provider'),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('tenants.id', ondelete='CASCADE'), index=True)
    provider: Mapped[BillingProvider] = mapped_column(Enum(BillingProvider), index=True)
    account_ref: Mapped[str] = mapped_column(String(255))
    metadata_json: Mapped[dict] = mapped_column('metadata', JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Entitlement(Base):
    __tablename__ = 'entitlements'
    __table_args__ = (
        UniqueConstraint('tenant_id', name='uq_entitlement_tenant'),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('tenants.id', ondelete='CASCADE'), index=True)
    plan_code: Mapped[str] = mapped_column(String(80), default='free')
    status: Mapped[str] = mapped_column(String(40), default='ACTIVE')
    monthly_read_quota: Mapped[int] = mapped_column(Integer, default=200)
    monthly_generate_quota: Mapped[int] = mapped_column(Integer, default=60)
    effective_from: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class EntitlementCourseScope(Base):
    __tablename__ = 'entitlement_course_scopes'
    __table_args__ = (
        UniqueConstraint('entitlement_id', 'course_id', name='uq_scope_entitlement_course'),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    entitlement_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('entitlements.id', ondelete='CASCADE'), index=True)
    course_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EntitlementUsageMonthly(Base):
    __tablename__ = 'entitlement_usage_monthly'
    __table_args__ = (
        UniqueConstraint('tenant_id', 'period_ym', 'metric', name='uq_entitlement_usage_period_metric'),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('tenants.id', ondelete='CASCADE'), index=True)
    period_ym: Mapped[str] = mapped_column(String(7), index=True)  # YYYY-MM
    metric: Mapped[str] = mapped_column(String(80), index=True)  # read|generate
    used_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
