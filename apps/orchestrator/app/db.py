from __future__ import annotations

from contextlib import contextmanager
import uuid
import time
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.billing.service import seed_default_plans
from app.config import settings
from app.rbac import Membership, Tenant, User
from app.models import Base
import app.billing_models  # noqa: F401
import app.rbac  # noqa: F401

engine = create_engine(settings.database_url, pool_pre_ping=True)


def _ensure_runtime_columns() -> None:
    statements = [
        "ALTER TABLE courses ADD COLUMN IF NOT EXISTS overview_markdown TEXT",
        "ALTER TABLE courses ADD COLUMN IF NOT EXISTS overview_markdown_zh TEXT",
        "ALTER TABLE courses ADD COLUMN IF NOT EXISTS outline_source VARCHAR(40) DEFAULT 'none'",
        "ALTER TABLE sections ADD COLUMN IF NOT EXISTS title_zh VARCHAR(500)",
        "ALTER TABLE lectures ADD COLUMN IF NOT EXISTS title_zh VARCHAR(500)",
        "ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS started_at TIMESTAMP",
        "ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS finished_at TIMESTAMP",
        "ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS last_action_at TIMESTAMP",
        "ALTER TABLE segment_caches ALTER COLUMN cache_key TYPE TEXT",
        "ALTER TABLE segment_caches ALTER COLUMN stage_name TYPE VARCHAR(255)",
        "ALTER TABLE sections ALTER COLUMN generated_content TYPE TEXT",
        "ALTER TABLE lectures ALTER COLUMN generated_content TYPE TEXT",
        "ALTER TABLE chapter_cache_versions ALTER COLUMN markdown_content TYPE TEXT",
        "ALTER TABLE lectures ALTER COLUMN model_profile TYPE VARCHAR(512)",
        "ALTER TABLE chapter_cache_versions ALTER COLUMN model_profile TYPE VARCHAR(512)",
        "ALTER TABLE categories ADD COLUMN IF NOT EXISTS tenant_id UUID",
        "ALTER TABLE courses ADD COLUMN IF NOT EXISTS tenant_id UUID",
        "ALTER TABLE sections ADD COLUMN IF NOT EXISTS tenant_id UUID",
        "ALTER TABLE lectures ADD COLUMN IF NOT EXISTS tenant_id UUID",
        "ALTER TABLE chapter_cache_versions ADD COLUMN IF NOT EXISTS tenant_id UUID",
        "ALTER TABLE agent_memory ADD COLUMN IF NOT EXISTS tenant_id UUID",
        "ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS tenant_id UUID",
        "ALTER TABLE export_jobs ADD COLUMN IF NOT EXISTS tenant_id UUID",
        "ALTER TABLE reading_history ADD COLUMN IF NOT EXISTS tenant_id UUID",
        "ALTER TABLE workflow_configs ADD COLUMN IF NOT EXISTS tenant_id UUID",
        "ALTER TABLE lecture_versions ADD COLUMN IF NOT EXISTS tenant_id UUID",
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS refresh_token_hash VARCHAR(128)",
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS user_agent TEXT",
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS ip_address VARCHAR(120)",
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS refresh_expires_at TIMESTAMP",
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS revoked_at TIMESTAMP",
        "ALTER TABLE sessions ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMP",
        "ALTER TABLE sessions ALTER COLUMN token TYPE TEXT"
    ]
    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))


def _bootstrap_default_tenant() -> None:
    with Session(bind=engine, expire_on_commit=False) as session:
        tenant = session.query(Tenant).filter(Tenant.slug == settings.auth_default_tenant_slug).one_or_none()
        if tenant is None:
            tenant = Tenant(
                id=uuid.uuid4(),
                name=settings.auth_default_tenant_name,
                slug=settings.auth_default_tenant_slug,
                plan='free',
                is_active=True
            )
            session.add(tenant)
            session.flush()

        seed_default_plans(session)

        # Optional bootstrap owner account.
        if settings.auth_initial_owner_email and settings.auth_initial_owner_password:
            from app.auth.service import hash_password

            owner = session.query(User).filter(User.email == settings.auth_initial_owner_email).one_or_none()
            if owner is None:
                owner = User(
                    email=settings.auth_initial_owner_email,
                    display_name='Owner',
                    password_hash=hash_password(settings.auth_initial_owner_password),
                    is_active=True
                )
                session.add(owner)
                session.flush()

            membership = session.query(Membership).filter(
                Membership.user_id == owner.id,
                Membership.tenant_id == tenant.id
            ).one_or_none()
            if membership is None:
                session.add(
                    Membership(
                        user_id=owner.id,
                        tenant_id=tenant.id,
                        role='owner',
                        is_default=True
                    )
                )
            elif membership.role != 'owner':
                membership.role = 'owner'
                membership.is_default = True

        # Safety net: if tenant has no owner (legacy data), promote the earliest member.
        owner_membership = session.query(Membership).filter(
            Membership.tenant_id == tenant.id,
            Membership.role == 'owner'
        ).order_by(Membership.joined_at.asc()).first()
        if owner_membership is None:
            first_member = session.query(Membership).filter(
                Membership.tenant_id == tenant.id
            ).order_by(Membership.joined_at.asc()).first()
            if first_member is not None:
                first_member.role = 'owner'
                first_member.is_default = True

        tenant_id = str(tenant.id)
        update_statements = [
            f"UPDATE categories SET tenant_id = '{tenant_id}'::uuid WHERE tenant_id IS NULL",
            f"UPDATE courses SET tenant_id = '{tenant_id}'::uuid WHERE tenant_id IS NULL",
            f"UPDATE sections SET tenant_id = '{tenant_id}'::uuid WHERE tenant_id IS NULL",
            f"UPDATE lectures SET tenant_id = '{tenant_id}'::uuid WHERE tenant_id IS NULL",
            f"UPDATE chapter_cache_versions SET tenant_id = '{tenant_id}'::uuid WHERE tenant_id IS NULL",
            f"UPDATE agent_memory SET tenant_id = '{tenant_id}'::uuid WHERE tenant_id IS NULL",
            f"UPDATE agent_runs SET tenant_id = '{tenant_id}'::uuid WHERE tenant_id IS NULL",
            f"UPDATE export_jobs SET tenant_id = '{tenant_id}'::uuid WHERE tenant_id IS NULL",
            f"UPDATE reading_history SET tenant_id = '{tenant_id}'::uuid WHERE tenant_id IS NULL",
            f"UPDATE workflow_configs SET tenant_id = '{tenant_id}'::uuid WHERE tenant_id IS NULL",
            f"UPDATE lecture_versions SET tenant_id = '{tenant_id}'::uuid WHERE tenant_id IS NULL"
        ]
        for statement in update_statements:
            session.execute(text(statement))

        session.commit()


def init_db() -> None:
    last_error: OperationalError | None = None
    for _ in range(12):
        try:
            Base.metadata.create_all(bind=engine)
            _ensure_runtime_columns()
            _bootstrap_default_tenant()
            return
        except OperationalError as exc:
            last_error = exc
            time.sleep(2)

    if last_error is not None:
        raise last_error


@contextmanager
def get_session() -> Session:
    session = Session(bind=engine, expire_on_commit=False)
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def session_dep():
    with get_session() as session:
        yield session
