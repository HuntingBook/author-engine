from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.billing_models import Entitlement, EntitlementCourseScope, EntitlementUsageMonthly


Metric = Literal['read', 'generate']


@dataclass
class EntitlementSnapshot:
    plan_code: str
    status: str
    monthly_read_quota: int
    monthly_generate_quota: int
    used_read: int
    used_generate: int
    allowed_courses: list[str]


def _period_ym(now: datetime | None = None) -> str:
    ts = now or datetime.utcnow()
    return f'{ts.year:04d}-{ts.month:02d}'


def get_or_create_entitlement(db: Session, tenant_id: UUID) -> Entitlement:
    row = db.scalar(select(Entitlement).where(Entitlement.tenant_id == tenant_id))
    if row:
        return row
    row = Entitlement(
        tenant_id=tenant_id,
        plan_code='free',
        status='ACTIVE',
        monthly_read_quota=120,
        monthly_generate_quota=20
    )
    db.add(row)
    db.flush()
    return row


def _usage_row(db: Session, tenant_id: UUID, metric: Metric, period_ym: str, *, create: bool = False) -> EntitlementUsageMonthly | None:
    row = db.scalar(
        select(EntitlementUsageMonthly).where(
            EntitlementUsageMonthly.tenant_id == tenant_id,
            EntitlementUsageMonthly.metric == metric,
            EntitlementUsageMonthly.period_ym == period_ym
        )
    )
    if row or not create:
        return row
    row = EntitlementUsageMonthly(
        tenant_id=tenant_id,
        period_ym=period_ym,
        metric=metric,
        used_count=0
    )
    db.add(row)
    db.flush()
    return row


def _allowed_course_ids(db: Session, entitlement_id: UUID) -> list[str]:
    rows = db.scalars(
        select(EntitlementCourseScope).where(EntitlementCourseScope.entitlement_id == entitlement_id)
    ).all()
    return [str(item.course_id) for item in rows]


def snapshot(db: Session, tenant_id: UUID) -> EntitlementSnapshot:
    ent = get_or_create_entitlement(db, tenant_id)
    period = _period_ym()
    read_row = _usage_row(db, tenant_id, 'read', period, create=True)
    gen_row = _usage_row(db, tenant_id, 'generate', period, create=True)
    return EntitlementSnapshot(
        plan_code=ent.plan_code,
        status=ent.status,
        monthly_read_quota=ent.monthly_read_quota,
        monthly_generate_quota=ent.monthly_generate_quota,
        used_read=read_row.used_count if read_row else 0,
        used_generate=gen_row.used_count if gen_row else 0,
        allowed_courses=_allowed_course_ids(db, ent.id)
    )


def can_access_course(db: Session, tenant_id: UUID, course_id: UUID) -> tuple[bool, str | None, EntitlementSnapshot]:
    snap = snapshot(db, tenant_id)
    if snap.status != 'ACTIVE':
        return False, '套餐未生效或已失效', snap
    if snap.allowed_courses and str(course_id) not in snap.allowed_courses:
        return False, '当前套餐不包含该课程', snap
    return True, None, snap


def can_consume_metric(db: Session, tenant_id: UUID, metric: Metric) -> tuple[bool, str | None, EntitlementSnapshot]:
    snap = snapshot(db, tenant_id)
    if snap.status != 'ACTIVE':
        return False, '套餐未生效或已失效', snap
    if metric == 'read' and snap.monthly_read_quota > 0 and snap.used_read >= snap.monthly_read_quota:
        return False, '本月阅读配额已用尽', snap
    if metric == 'generate' and snap.monthly_generate_quota > 0 and snap.used_generate >= snap.monthly_generate_quota:
        return False, '本月生成配额已用尽', snap
    return True, None, snap


def consume_metric(db: Session, tenant_id: UUID, metric: Metric) -> EntitlementSnapshot:
    period = _period_ym()
    row = _usage_row(db, tenant_id, metric, period, create=True)
    if row:
        row.used_count += 1
        row.updated_at = datetime.utcnow()
        db.flush()
    return snapshot(db, tenant_id)
