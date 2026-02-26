from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.billing.providers import alipay, stripe, wechat
from app.billing_models import (
    BillingPlan,
    BillingProvider,
    BillingStatus,
    BillingSubscription,
    BillingTransaction,
    Entitlement,
    EntitlementCourseScope
)
from app.config import settings


def seed_default_plans(db: Session) -> None:
    defaults = [
        ('free', '免费版', 0.0, 120, 20),
        ('pro', '专业版', 29.0, 1200, 240),
        ('team', '团队版', 99.0, 5000, 1200)
    ]
    for code, name, price, read_quota, gen_quota in defaults:
        row = db.scalar(select(BillingPlan).where(BillingPlan.code == code))
        if row:
            continue
        db.add(
            BillingPlan(
                code=code,
                name=name,
                price_monthly=price,
                currency=settings.billing_currency,
                monthly_read_quota=read_quota,
                monthly_generate_quota=gen_quota,
                features={'courseScope': True, 'quota': True}
            )
        )
    db.flush()


def list_active_plans(db: Session) -> list[BillingPlan]:
    return db.scalars(
        select(BillingPlan).where(BillingPlan.is_active == True).order_by(BillingPlan.price_monthly.asc())  # noqa: E712
    ).all()


def create_checkout(
    db: Session,
    *,
    tenant_id: UUID,
    provider: str,
    plan_code: str
) -> dict[str, Any]:
    plan = db.scalar(select(BillingPlan).where(BillingPlan.code == plan_code, BillingPlan.is_active == True))  # noqa: E712
    if not plan:
        raise ValueError('Invalid plan code')

    provider_name = provider.lower()
    if provider_name == BillingProvider.STRIPE.value:
        result = stripe.create_checkout_session(
            tenant_id=str(tenant_id),
            plan_code=plan.code,
            amount=plan.price_monthly,
            currency=plan.currency
        )
        checkout_url, external_id = result.checkout_url, result.external_id
    elif provider_name == BillingProvider.ALIPAY.value:
        result = alipay.create_checkout_page(
            tenant_id=str(tenant_id),
            plan_code=plan.code,
            amount=plan.price_monthly,
            currency=plan.currency
        )
        checkout_url, external_id = result.checkout_url, result.external_id
    elif provider_name == BillingProvider.WECHAT.value:
        result = wechat.create_checkout_order(
            tenant_id=str(tenant_id),
            plan_code=plan.code,
            amount=plan.price_monthly,
            currency=plan.currency
        )
        checkout_url, external_id = result.checkout_url, result.external_id
    else:
        raise ValueError('Unsupported provider')

    tx = BillingTransaction(
        tenant_id=tenant_id,
        provider=BillingProvider(provider_name),
        external_transaction_id=external_id,
        status=BillingStatus.PENDING,
        amount=plan.price_monthly,
        currency=plan.currency,
        payload={'plan_code': plan.code}
    )
    db.add(tx)
    db.flush()
    return {
        'checkoutUrl': checkout_url,
        'provider': provider_name,
        'planCode': plan.code,
        'transactionId': str(tx.id)
    }


def _upsert_subscription(
    db: Session,
    *,
    tenant_id: UUID,
    plan: BillingPlan,
    provider: BillingProvider,
    external_id: str,
    status: BillingStatus
) -> BillingSubscription:
    row = db.scalar(
        select(BillingSubscription).where(
            BillingSubscription.tenant_id == tenant_id,
            BillingSubscription.provider == provider
        )
    )
    if row is None:
        row = BillingSubscription(
            tenant_id=tenant_id,
            provider=provider,
            plan_id=plan.id
        )
        db.add(row)
    row.plan_id = plan.id
    row.status = status
    row.external_subscription_id = external_id
    row.current_period_start = datetime.utcnow()
    row.current_period_end = datetime.utcnow() + timedelta(days=30)
    row.updated_at = datetime.utcnow()
    db.flush()
    return row


def _sync_entitlement_from_plan(db: Session, *, tenant_id: UUID, plan: BillingPlan, active: bool) -> Entitlement:
    entitlement = db.scalar(select(Entitlement).where(Entitlement.tenant_id == tenant_id))
    if entitlement is None:
        entitlement = Entitlement(tenant_id=tenant_id)
        db.add(entitlement)
    entitlement.plan_code = plan.code
    entitlement.status = 'ACTIVE' if active else 'INACTIVE'
    entitlement.monthly_read_quota = plan.monthly_read_quota
    entitlement.monthly_generate_quota = plan.monthly_generate_quota
    entitlement.effective_from = datetime.utcnow()
    entitlement.effective_to = datetime.utcnow() + timedelta(days=30) if active else datetime.utcnow()
    db.flush()
    return entitlement


def _parse_event(provider: str, payload: dict[str, Any]) -> dict[str, Any]:
    provider_name = provider.lower()
    if provider_name == BillingProvider.STRIPE.value:
        return stripe.parse_webhook_event(payload)
    if provider_name == BillingProvider.ALIPAY.value:
        return alipay.parse_notify_payload(payload)
    if provider_name == BillingProvider.WECHAT.value:
        return wechat.parse_notify_payload(payload)
    raise ValueError('Unsupported provider')


def apply_webhook_event(db: Session, *, provider: str, payload: dict[str, Any]) -> dict[str, Any]:
    event = _parse_event(provider, payload)
    external_id = event.get('external_id') or ''
    if not external_id:
        raise ValueError('Missing external transaction id')

    tx = db.scalar(
        select(BillingTransaction).where(
            BillingTransaction.provider == BillingProvider(provider.lower()),
            BillingTransaction.external_transaction_id == external_id
        )
    )
    if tx is None:
        raise ValueError('Transaction not found')

    tenant_id = tx.tenant_id
    plan_code = str(event.get('plan_code') or tx.payload.get('plan_code') or 'free')
    plan = db.scalar(select(BillingPlan).where(BillingPlan.code == plan_code))
    if plan is None:
        plan = db.scalar(select(BillingPlan).where(BillingPlan.code == 'free'))
    if plan is None:
        raise ValueError('Billing plan missing')

    status_text = str(event.get('status') or 'PENDING').upper()
    success_states = {'SUCCEEDED', 'SUCCESS', 'TRADE_SUCCESS', 'PAID'}
    status = BillingStatus.ACTIVE if status_text in success_states else BillingStatus.PENDING

    tx.status = status
    tx.payload = payload
    tx.updated_at = datetime.utcnow()

    _upsert_subscription(
        db,
        tenant_id=tenant_id,
        plan=plan,
        provider=BillingProvider(provider.lower()),
        external_id=external_id,
        status=status
    )
    _sync_entitlement_from_plan(
        db,
        tenant_id=tenant_id,
        plan=plan,
        active=(status == BillingStatus.ACTIVE)
    )
    db.flush()
    return {
        'status': status.value,
        'tenantId': str(tenant_id),
        'planCode': plan.code
    }


def get_tenant_subscription(db: Session, tenant_id: UUID) -> BillingSubscription | None:
    return db.scalar(
        select(BillingSubscription).where(BillingSubscription.tenant_id == tenant_id).order_by(BillingSubscription.updated_at.desc())
    )


def replace_course_scopes(db: Session, entitlement_id: UUID, course_ids: list[UUID]) -> None:
    rows = db.scalars(select(EntitlementCourseScope).where(EntitlementCourseScope.entitlement_id == entitlement_id)).all()
    for row in rows:
        db.delete(row)
    for course_id in course_ids:
        db.add(EntitlementCourseScope(entitlement_id=entitlement_id, course_id=course_id))
    db.flush()
