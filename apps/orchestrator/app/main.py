from __future__ import annotations

import asyncio
from collections import defaultdict
import json
import math
import re
import time
from datetime import datetime, timedelta
from typing import Generator
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from prometheus_client import Counter, Histogram, make_asgi_app
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.auth.deps import RequestActor, current_actor, require_permission
from app.auth.schemas import (
    AdminResetPasswordRequest,
    AuthSessionPayload,
    LoginRequest,
    LogoutResponse,
    RefreshRequest,
    RegisterRequest,
    TenantSessionResponse
)
from app.auth.service import (
    create_auth_session,
    find_session_by_refresh_token,
    get_membership,
    issue_access_token_for_session,
    log_auth_event,
    resolve_default_membership,
    revoke_all_sessions,
    revoke_session,
    verify_password
)
from app.billing.service import (
    apply_webhook_event,
    create_checkout,
    get_tenant_subscription,
    list_active_plans,
    replace_course_scopes
)
from app.billing_models import Entitlement
from app.cache import (
    build_source_hash,
    get_lecture_cache,
    invalidate_lecture_cache,
    lecture_cache_key,
    set_lecture_cache
)
from app.config import settings
from app.content_postprocess import strip_book_navigation
from app.db import get_session, init_db
from app.llm_client import complete_cached, get_llm_adaptive_snapshot
from app.models import AgentRun, AgentRunEvent, Category, ChapterCacheVersion, Course, ExportJob, JobStatus, Lecture, Section
from app.quality import evaluate_markdown
from app.queue import enqueue_batch, enqueue_export, enqueue_generation, is_active_job, redis_client, remove_queued_job
from app.rbac import Membership, Role, RolePermission, Session as AuthSession, Tenant, User
from app.run_events import append_run_event
from app.scanner import (
    localize_course_records,
    regenerate_course_outline,
    regenerate_course_overview,
    run_scan
)
from app.entitlement.service import can_access_course, can_consume_metric, consume_metric, get_or_create_entitlement, snapshot
from app.services.exporter import export_lecture_file
from app.schemas import (
    CategoryTree,
    CourseOutlineUpdateRequest,
    CourseOverviewUpdateRequest,
    CostBreakdown,
    CourseDetailResponse,
    EnqueueResponse,
    ExportRequest,
    JobsResponse,
    JobSummary,
    LectureContentResponse,
    LectureGenerationMeta,
    LectureTree,
    LibraryTreeResponse,
    QualityGateResult,
    ScanProgressResponse,
    ScanResponse,
    SectionTree
)

app = FastAPI(title='ML Book Orchestrator', version='0.1.0')
app.mount('/metrics', make_asgi_app())

SCAN_COUNTER = Counter('mlbook_scan_total', 'Total scan requests')
GENERATE_COUNTER = Counter('mlbook_generate_total', 'Total lecture generation requests')
GENERATE_LATENCY = Histogram('mlbook_generate_latency_seconds', 'Lecture generation endpoint latency')

app.add_middleware(
    CORSMiddleware,
    allow_origins=['*'],
    allow_methods=['*'],
    allow_headers=['*']
)


def session_dep() -> Generator[Session, None, None]:
    with get_session() as session:
        yield session


def _client_ip(request: Request) -> str | None:
    xff = request.headers.get('x-forwarded-for')
    if xff:
        return xff.split(',')[0].strip()
    if request.client:
        return request.client.host
    return None


def _set_auth_cookies(response: Response, access_token: str, refresh_token: str) -> None:
    cookie_common = {
        'httponly': True,
        'secure': settings.auth_cookie_secure,
        'samesite': 'lax'
    }
    if settings.auth_cookie_domain:
        cookie_common['domain'] = settings.auth_cookie_domain
    response.set_cookie(
        'access_token',
        access_token,
        max_age=settings.auth_access_ttl_seconds,
        path='/',
        **cookie_common
    )
    response.set_cookie(
        'refresh_token',
        refresh_token,
        max_age=settings.auth_refresh_ttl_seconds,
        path='/api/auth',
        **cookie_common
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie('access_token', path='/')
    response.delete_cookie('refresh_token', path='/api/auth')


def _auth_rate_limit_or_raise(
    *,
    scope: str,
    key: str,
    limit: int,
    window_seconds: int,
    message: str
) -> None:
    safe_key = re.sub(r'[^a-zA-Z0-9:_@.-]+', '_', key.strip().lower())
    redis_key = f'auth:ratelimit:{scope}:{safe_key}'
    current = redis_client.incr(redis_key)
    if current == 1:
        redis_client.expire(redis_key, window_seconds)
    if current > limit:
        raise HTTPException(status_code=429, detail=message)


_EDIT_ROLES = {'owner', 'admin', 'editor'}
_READONLY_COURSE_STATUS = {'PUBLISHED'}
_READ_QUOTA_DEDUPE_SECONDS = 30 * 60
_SUPER_ROLES = {'owner', 'admin'}
_QUEUED_GRACE_SECONDS = 90
_RUNNING_GRACE_SECONDS = 120
_SCAN_PROGRESS_TTL_SECONDS = 60 * 30


def _request_role(request: Request) -> str:
    role = (request.headers.get('x-user-role') or request.headers.get('x-role') or '').strip().lower()
    return role or 'viewer'


def _scan_progress_key(tenant_id: UUID) -> str:
    return f'scan:progress:{tenant_id}'


def _read_scan_progress(tenant_id: UUID) -> dict:
    raw = redis_client.get(_scan_progress_key(tenant_id))
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except Exception:
        return {}


def _write_scan_progress(tenant_id: UUID, payload: dict) -> None:
    redis_client.set(
        _scan_progress_key(tenant_id),
        json.dumps(payload, ensure_ascii=False),
        ex=_SCAN_PROGRESS_TTL_SECONDS
    )


def _ensure_course_edit_permission(course: Course, request: Request) -> None:
    role = _request_role(request)
    if role not in _EDIT_ROLES:
        raise HTTPException(status_code=403, detail='当前角色无编辑权限')
    if (course.status or '').upper() in _READONLY_COURSE_STATUS:
        raise HTTPException(status_code=409, detail='课程已发布，当前为只读状态')


def _raise_permission_denied(reason: str, entitlement_snapshot: object | None = None) -> None:
    detail: dict[str, object] = {
        'permissionDeniedReason': reason
    }
    if entitlement_snapshot is not None:
        detail['entitlementSnapshot'] = {
            'planCode': getattr(entitlement_snapshot, 'plan_code', None),
            'status': getattr(entitlement_snapshot, 'status', None),
            'monthlyReadQuota': getattr(entitlement_snapshot, 'monthly_read_quota', None),
            'monthlyGenerateQuota': getattr(entitlement_snapshot, 'monthly_generate_quota', None),
            'usedRead': getattr(entitlement_snapshot, 'used_read', None),
            'usedGenerate': getattr(entitlement_snapshot, 'used_generate', None),
            'allowedCourses': getattr(entitlement_snapshot, 'allowed_courses', None)
        }
    raise HTTPException(status_code=403, detail=detail)


def _is_super_actor(actor: RequestActor) -> bool:
    return (actor.role or '').lower() in _SUPER_ROLES


def _ensure_course_entitlement_or_raise(session: Session, actor: RequestActor, course_id: UUID) -> None:
    if _is_super_actor(actor):
        return
    course_ok, course_reason, ent_snap = can_access_course(session, actor.tenant_id, course_id)
    if not course_ok:
        _raise_permission_denied(course_reason or '当前套餐不包含该课程', ent_snap)


def _consume_metric_or_raise(session: Session, actor: RequestActor, metric: str) -> None:
    if _is_super_actor(actor):
        return
    quota_ok, quota_reason, quota_snap = can_consume_metric(session, actor.tenant_id, metric)
    if not quota_ok:
        fallback = '本月配额已用尽' if metric == 'read' else '本月生成配额已用尽'
        _raise_permission_denied(quota_reason or fallback, quota_snap)
    consume_metric(session, actor.tenant_id, metric)


def _find_active_generation_run(session: Session, tenant_id: UUID, lecture_id: UUID) -> AgentRun | None:
    now = datetime.utcnow()
    candidates = session.scalars(
        select(AgentRun)
        .where(
            AgentRun.tenant_id == tenant_id,
            AgentRun.lecture_id == lecture_id,
            AgentRun.run_type == 'GENERATE_LECTURE'
        )
        .order_by(desc(AgentRun.created_at))
        .limit(12)
    ).all()
    touched = False
    for run in candidates:
        normalized_stage = _normalize_stage_node_id(run.stage)
        if run.status == JobStatus.RUNNING:
            if is_active_job(str(run.id)):
                return run
            activity_at = run.last_action_at or run.started_at or run.updated_at or run.created_at
            if now - activity_at <= timedelta(seconds=_RUNNING_GRACE_SECONDS):
                return run
            run.status = JobStatus.FAILED
            run.stage = 'WORKER_LOST'
            run.message = '任务执行中断（Worker 已离线或异常退出），请重新生成'
            run.finished_at = run.finished_at or datetime.utcnow()
            run.last_action_at = datetime.utcnow()
            append_run_event(session, run, node_id='worker_lost', level='error', message=run.message)
            touched = True
            continue
        if run.status == JobStatus.QUEUED and normalized_stage != 'queue_paused':
            if is_active_job(str(run.id)):
                return run
            if now - run.created_at > timedelta(seconds=20):
                run.status = JobStatus.FAILED
                run.stage = run.stage or 'WORKER_LOST'
                run.message = '任务队列记录已丢失，请重新生成'
                run.finished_at = run.finished_at or datetime.utcnow()
                run.last_action_at = datetime.utcnow()
                touched = True
    if touched:
        session.flush()
    return None


def _enqueue_generation_lock_key(tenant_id: UUID, lecture_id: UUID) -> str:
    return f'enqueue:generate:{tenant_id}:{lecture_id}'


def _acquire_enqueue_generation_lock(tenant_id: UUID, lecture_id: UUID, owner: str) -> bool:
    return bool(
        redis_client.set(
            _enqueue_generation_lock_key(tenant_id, lecture_id),
            owner,
            nx=True,
            ex=20
        )
    )


def _release_enqueue_generation_lock(tenant_id: UUID, lecture_id: UUID, owner: str) -> None:
    key = _enqueue_generation_lock_key(tenant_id, lecture_id)
    release_script = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('DEL', KEYS[1])
else
  return 0
end
"""
    try:
        redis_client.eval(release_script, 1, key, owner)
    except Exception:
        return


def _normalize_stage_node_id(stage: str | None) -> str:
    if not stage:
        return ''
    normalized = re.sub(r'[^a-zA-Z0-9]+', '_', stage.strip()).strip('_').lower()
    return normalized


def _fallback_node_id_for_status(status: JobStatus) -> str:
    if status == JobStatus.QUEUED:
        return 'queue_dispatcher'
    if status == JobStatus.RUNNING:
        return 'dag_orchestrator'
    if status == JobStatus.NEEDS_REVIEW:
        return 'quality_inspector'
    if status == JobStatus.FAILED:
        return 'error_handler'
    if status == JobStatus.CANCELED:
        return 'scheduler'
    return 'formatter'


def _reconcile_stale_queued_runs(session: Session, runs: list[AgentRun]) -> None:
    now = datetime.utcnow()
    touched = False
    for run in runs:
        normalized_stage = _normalize_stage_node_id(run.stage)
        if run.status == JobStatus.FAILED and normalized_stage == 'worker_lost':
            expected_message = '任务执行中断（Worker 已离线或异常退出），请重新生成'
            if run.message != expected_message:
                run.message = expected_message
                run.last_action_at = datetime.utcnow()
                touched = True
            continue

        if run.status == JobStatus.QUEUED:
            if normalized_stage == 'queue_paused':
                continue
            # Fresh queued jobs may still be waiting for worker pickup.
            if now - run.created_at < timedelta(seconds=_QUEUED_GRACE_SECONDS):
                continue
            # If RQ no longer treats this job as active, treat it as dropped/failed.
            if not is_active_job(str(run.id)):
                run.status = JobStatus.FAILED
                run.stage = run.stage or 'WORKER_LOST'
                run.message = '任务队列记录已丢失，请重新生成'
                run.finished_at = run.finished_at or datetime.utcnow()
                run.last_action_at = datetime.utcnow()
                append_run_event(session, run, node_id='worker_lost', level='error', message=run.message)
                touched = True
            continue

        if run.status == JobStatus.RUNNING:
            activity_at = run.last_action_at or run.started_at or run.updated_at or run.created_at
            if now - activity_at < timedelta(seconds=_RUNNING_GRACE_SECONDS):
                continue
            if not is_active_job(str(run.id)):
                run.status = JobStatus.FAILED
                run.stage = 'WORKER_LOST'
                run.message = '任务执行中断（Worker 已离线或异常退出），请重新生成'
                run.finished_at = run.finished_at or datetime.utcnow()
                run.last_action_at = datetime.utcnow()
                append_run_event(session, run, node_id='worker_lost', level='error', message=run.message)
                touched = True
    if touched:
        session.flush()


_DAG_NODE_ORDER = [
    'chief_editor',
    'knowledge_parser',
    'context_keeper',
    'struct_designer',
    'content_writer',
    'pre_quality',
    'language_polisher',
    'style_controller',
    'quality_inspector',
    'formatter'
]

_DAG_STAGE_TO_NODE = {
    'queue_pending': 'chief_editor',
    'queue_paused': 'chief_editor',
    'queue_canceled': 'chief_editor',
    'chief_editor': 'chief_editor',
    'knowledge_parser': 'knowledge_parser',
    'context_keeper': 'context_keeper',
    'struct_designer': 'struct_designer',
    'content_writer': 'content_writer',
    'pre_quality': 'pre_quality',
    'language_polisher': 'language_polisher',
    'style_controller': 'style_controller',
    'quality_inspector': 'quality_inspector',
    'formatter': 'formatter',
    'dag_running': 'content_writer',
    'quality_gate': 'quality_inspector',
    'cache_hit': 'formatter',
    'worker_error': 'content_writer',
    'worker_lost': 'content_writer',
    'batch_dispatch': 'struct_designer',
    'batch_subtask': 'content_writer'
}


def _compute_dag_node_status(run: AgentRun, node_id: str) -> str:
    normalized_stage = _normalize_stage_node_id(run.stage)

    if run.status == JobStatus.PASSED:
        return JobStatus.PASSED.value
    if run.status == JobStatus.CANCELED:
        return JobStatus.CANCELED.value
    if run.status == JobStatus.NEEDS_REVIEW:
        target = 'quality_inspector'
        if node_id == target:
            return JobStatus.NEEDS_REVIEW.value
        node_idx = _DAG_NODE_ORDER.index(node_id)
        target_idx = _DAG_NODE_ORDER.index(target)
        return JobStatus.PASSED.value if node_idx < target_idx else JobStatus.QUEUED.value
    if run.status == JobStatus.QUEUED:
        if normalized_stage == 'queue_paused':
            return JobStatus.CANCELED.value if node_id == 'chief_editor' else JobStatus.QUEUED.value
        return JobStatus.QUEUED.value

    stage_node = _DAG_STAGE_TO_NODE.get(normalized_stage, 'chief_editor')
    stage_idx = _DAG_NODE_ORDER.index(stage_node)
    node_idx = _DAG_NODE_ORDER.index(node_id)

    if run.status == JobStatus.RUNNING:
        if node_idx < stage_idx:
            return JobStatus.PASSED.value
        if node_id == stage_node:
            return JobStatus.RUNNING.value
        return JobStatus.QUEUED.value

    if run.status == JobStatus.FAILED:
        if normalized_stage in {'worker_error', 'worker_lost'}:
            return JobStatus.FAILED.value if node_id == 'content_writer' else (
                JobStatus.PASSED.value if node_idx < _DAG_NODE_ORDER.index('content_writer') else JobStatus.QUEUED.value
            )
        if node_idx < stage_idx:
            return JobStatus.PASSED.value
        if node_id == stage_node:
            return JobStatus.FAILED.value
        return JobStatus.QUEUED.value

    return JobStatus.QUEUED.value


@app.on_event('startup')
def on_startup() -> None:
    init_db()


@app.get('/health')
def health() -> dict[str, str]:
    return {'status': 'ok'}


@app.post('/api/auth/register', response_model=TenantSessionResponse)
def auth_register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    session: Session = Depends(session_dep)
) -> TenantSessionResponse:
    client_ip = _client_ip(request) or 'unknown'
    _auth_rate_limit_or_raise(
        scope='register_ip',
        key=client_ip,
        limit=12,
        window_seconds=3600,
        message='注册尝试过于频繁，请稍后再试'
    )
    _auth_rate_limit_or_raise(
        scope='register_email',
        key=payload.email,
        limit=6,
        window_seconds=3600,
        message='该邮箱注册尝试过于频繁，请稍后再试'
    )

    existing = session.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise HTTPException(status_code=409, detail='邮箱已注册')

    tenant = session.scalar(select(Tenant).where(Tenant.slug == settings.auth_default_tenant_slug))
    if tenant is None:
        raise HTTPException(status_code=500, detail='默认租户不存在')

    from app.auth.service import hash_password

    user = User(
        email=payload.email,
        display_name=payload.displayName.strip(),
        password_hash=hash_password(payload.password),
        is_active=True
    )
    session.add(user)
    session.flush()

    tenant_member_count = session.scalar(
        select(func.count()).select_from(Membership).where(Membership.tenant_id == tenant.id)
    ) or 0
    assigned_role = 'owner' if tenant_member_count == 0 else 'viewer'

    membership = Membership(
        user_id=user.id,
        tenant_id=tenant.id,
        role=assigned_role,
        is_default=True
    )
    session.add(membership)
    session.flush()

    auth_session, session_token, refresh_token = create_auth_session(
        session,
        user_id=user.id,
        tenant_id=tenant.id,
        user_agent=request.headers.get('user-agent'),
        ip_address=_client_ip(request)
    )
    access_token = issue_access_token_for_session(
        user=user,
        tenant=tenant,
        membership=membership,
        auth_session=auth_session
    )
    _set_auth_cookies(response, access_token, refresh_token)
    log_auth_event(
        session,
        event_type='REGISTER',
        user_id=user.id,
        tenant_id=tenant.id,
        ip_address=_client_ip(request),
        user_agent=request.headers.get('user-agent')
    )

    return TenantSessionResponse(
        tenantId=tenant.id,
        tenantName=tenant.name,
        role=assigned_role,  # type: ignore[arg-type]
        userId=user.id,
        displayName=user.display_name,
        email=user.email,
        sessionToken=access_token if payload.useBearer else session_token,
        refreshToken=refresh_token if payload.useBearer else None
    )


@app.post('/api/auth/login', response_model=TenantSessionResponse)
def auth_login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: Session = Depends(session_dep)
) -> TenantSessionResponse:
    client_ip = _client_ip(request) or 'unknown'
    _auth_rate_limit_or_raise(
        scope='login_ip',
        key=client_ip,
        limit=60,
        window_seconds=300,
        message='登录过于频繁，请稍后重试'
    )
    _auth_rate_limit_or_raise(
        scope='login_email',
        key=payload.email,
        limit=24,
        window_seconds=300,
        message='该账号登录过于频繁，请稍后重试'
    )

    user = session.scalar(select(User).where(User.email == payload.email))
    if user is None or not verify_password(user.password_hash, payload.password):
        log_auth_event(
            session,
            event_type='LOGIN',
            status='FAILED',
            user_id=user.id if user else None,
            message='invalid_credentials',
            ip_address=_client_ip(request),
            user_agent=request.headers.get('user-agent')
        )
        raise HTTPException(status_code=401, detail='邮箱或密码错误')
    if not user.is_active:
        raise HTTPException(status_code=403, detail='账号已停用，请联系管理员')

    membership = resolve_default_membership(session, user_id=user.id)
    if membership is None:
        raise HTTPException(status_code=403, detail='账号未加入任何租户')
    tenant = session.scalar(select(Tenant).where(Tenant.id == membership.tenant_id))
    if tenant is None:
        raise HTTPException(status_code=403, detail='租户不存在')

    auth_session, session_token, refresh_token = create_auth_session(
        session,
        user_id=user.id,
        tenant_id=tenant.id,
        user_agent=request.headers.get('user-agent'),
        ip_address=_client_ip(request)
    )
    access_token = issue_access_token_for_session(
        user=user,
        tenant=tenant,
        membership=membership,
        auth_session=auth_session
    )
    _set_auth_cookies(response, access_token, refresh_token)

    log_auth_event(
        session,
        event_type='LOGIN',
        user_id=user.id,
        tenant_id=tenant.id,
        ip_address=_client_ip(request),
        user_agent=request.headers.get('user-agent')
    )

    return TenantSessionResponse(
        tenantId=tenant.id,
        tenantName=tenant.name,
        role=membership.role,  # type: ignore[arg-type]
        userId=user.id,
        displayName=user.display_name,
        email=user.email,
        sessionToken=access_token if payload.useBearer else session_token,
        refreshToken=refresh_token if payload.useBearer else None
    )


@app.post('/api/auth/refresh', response_model=TenantSessionResponse)
def auth_refresh(
    payload: RefreshRequest,
    request: Request,
    response: Response,
    session: Session = Depends(session_dep)
) -> TenantSessionResponse:
    refresh_token = payload.refreshToken or request.cookies.get('refresh_token')
    if not refresh_token:
        raise HTTPException(status_code=401, detail='缺少 refresh token')

    auth_session = find_session_by_refresh_token(session, refresh_token)
    if auth_session is None or auth_session.refresh_expires_at < datetime.utcnow():
        raise HTTPException(status_code=401, detail='refresh token 无效或已过期')

    user = session.scalar(select(User).where(User.id == auth_session.user_id))
    tenant = session.scalar(select(Tenant).where(Tenant.id == auth_session.tenant_id))
    membership = get_membership(session, user_id=auth_session.user_id, tenant_id=auth_session.tenant_id)
    if user is None or tenant is None or membership is None:
        raise HTTPException(status_code=403, detail='账号或租户无效')

    auth_session.expires_at = datetime.utcnow() + timedelta(seconds=settings.auth_access_ttl_seconds)
    auth_session.last_seen_at = datetime.utcnow()
    access_token = issue_access_token_for_session(
        user=user,
        tenant=tenant,
        membership=membership,
        auth_session=auth_session
    )
    _set_auth_cookies(response, access_token, refresh_token)

    return TenantSessionResponse(
        tenantId=tenant.id,
        tenantName=tenant.name,
        role=membership.role,  # type: ignore[arg-type]
        userId=user.id,
        displayName=user.display_name,
        email=user.email,
        sessionToken=access_token if payload.useBearer else None,
        refreshToken=refresh_token if payload.useBearer else None
    )


@app.post('/api/auth/logout', response_model=LogoutResponse)
def auth_logout(
    request: Request,
    response: Response,
    actor: RequestActor = Depends(current_actor),
    session: Session = Depends(session_dep)
) -> LogoutResponse:
    auth_session = session.scalar(select(AuthSession).where(AuthSession.id == actor.session_id))
    if auth_session:
        revoke_session(session, auth_session)
    _clear_auth_cookies(response)
    log_auth_event(
        session,
        event_type='LOGOUT',
        user_id=actor.user_id,
        tenant_id=actor.tenant_id,
        ip_address=_client_ip(request),
        user_agent=request.headers.get('user-agent')
    )
    return LogoutResponse()


@app.post('/api/auth/logout-all', response_model=LogoutResponse)
def auth_logout_all(
    request: Request,
    response: Response,
    actor: RequestActor = Depends(current_actor),
    session: Session = Depends(session_dep)
) -> LogoutResponse:
    revoke_all_sessions(session, user_id=actor.user_id, tenant_id=actor.tenant_id)
    _clear_auth_cookies(response)
    log_auth_event(
        session,
        event_type='LOGOUT_ALL',
        user_id=actor.user_id,
        tenant_id=actor.tenant_id,
        ip_address=_client_ip(request),
        user_agent=request.headers.get('user-agent')
    )
    return LogoutResponse()


@app.get('/api/auth/session', response_model=AuthSessionPayload)
def auth_session_info(actor: RequestActor = Depends(current_actor)) -> AuthSessionPayload:
    return AuthSessionPayload(
        authenticated=True,
        tenantId=actor.tenant_id,
        tenantName=actor.tenant_name,
        role=actor.role,
        userId=actor.user_id,
        displayName=actor.display_name,
        email=actor.email,
        permissions=actor.permissions,
        expiresAt=actor.expires_at.isoformat()
    )


@app.post('/api/auth/admin-reset-password', response_model=LogoutResponse)
def admin_reset_password(
    payload: AdminResetPasswordRequest,
    request: Request,
    actor: RequestActor = Depends(require_permission('users', 'write')),
    session: Session = Depends(session_dep)
) -> LogoutResponse:
    if actor.role not in {'owner', 'admin'}:
        raise HTTPException(status_code=403, detail='仅 owner/admin 可重置密码')
    target = session.scalar(select(User).where(User.id == payload.userId))
    if target is None:
        raise HTTPException(status_code=404, detail='用户不存在')
    target_membership = session.scalar(
        select(Membership).where(
            Membership.user_id == target.id,
            Membership.tenant_id == actor.tenant_id
        )
    )
    if target_membership is None:
        raise HTTPException(status_code=404, detail='目标用户不在当前租户')

    from app.auth.service import hash_password

    target.password_hash = hash_password(payload.newPassword)
    revoke_all_sessions(session, user_id=target.id, tenant_id=actor.tenant_id)
    log_auth_event(
        session,
        event_type='ADMIN_RESET_PASSWORD',
        user_id=actor.user_id,
        tenant_id=actor.tenant_id,
        ip_address=_client_ip(request),
        user_agent=request.headers.get('user-agent'),
        payload={'target_user_id': str(target.id)}
    )
    return LogoutResponse()


@app.get('/api/tenants/current')
def current_tenant(actor: RequestActor = Depends(current_actor), session: Session = Depends(session_dep)) -> dict:
    tenant = session.scalar(select(Tenant).where(Tenant.id == actor.tenant_id))
    if tenant is None:
        raise HTTPException(status_code=404, detail='租户不存在')
    return {
        'id': str(tenant.id),
        'name': tenant.name,
        'slug': tenant.slug,
        'plan': tenant.plan,
        'isActive': tenant.is_active
    }


@app.get('/api/tenants/current/members')
def list_tenant_members(
    actor: RequestActor = Depends(require_permission('users', 'read')),
    session: Session = Depends(session_dep)
) -> dict:
    memberships = session.scalars(
        select(Membership).where(Membership.tenant_id == actor.tenant_id).order_by(Membership.joined_at.asc())
    ).all()
    user_ids = [m.user_id for m in memberships]
    users = {}
    if user_ids:
        for user in session.scalars(select(User).where(User.id.in_(user_ids))).all():
            users[user.id] = user
    return {
        'members': [
            {
                'membershipId': str(m.id),
                'userId': str(m.user_id),
                'email': users[m.user_id].email if m.user_id in users else None,
                'displayName': users[m.user_id].display_name if m.user_id in users else None,
                'role': m.role,
                'isDefault': m.is_default,
                'joinedAt': m.joined_at.isoformat()
            }
            for m in memberships
        ]
    }


@app.post('/api/tenants/current/members')
def add_tenant_member(
    payload: dict,
    actor: RequestActor = Depends(require_permission('users', 'invite')),
    session: Session = Depends(session_dep)
) -> dict:
    email = str(payload.get('email') or '').strip().lower()
    display_name = str(payload.get('displayName') or email.split('@')[0]).strip()
    role = str(payload.get('role') or 'viewer').strip().lower()
    if not email:
        raise HTTPException(status_code=400, detail='email is required')
    if role not in {'owner', 'admin', 'editor', 'viewer'}:
        raise HTTPException(status_code=400, detail='invalid role')

    user = session.scalar(select(User).where(User.email == email))
    if user is None:
        from app.auth.service import hash_password

        temp_password = payload.get('tempPassword') or 'ChangeMe123!'
        user = User(
            email=email,
            display_name=display_name,
            password_hash=hash_password(str(temp_password)),
            is_active=True
        )
        session.add(user)
        session.flush()

    existing = session.scalar(
        select(Membership).where(
            Membership.user_id == user.id,
            Membership.tenant_id == actor.tenant_id
        )
    )
    if existing:
        existing.role = role
        session.flush()
        return {'status': 'updated', 'membershipId': str(existing.id)}

    membership = Membership(
        user_id=user.id,
        tenant_id=actor.tenant_id,
        role=role,
        is_default=False
    )
    session.add(membership)
    session.flush()
    return {'status': 'created', 'membershipId': str(membership.id)}


@app.patch('/api/tenants/current/members/{member_id}/role')
def update_member_role(
    member_id: UUID,
    payload: dict,
    actor: RequestActor = Depends(require_permission('users', 'write')),
    session: Session = Depends(session_dep)
) -> dict:
    role = str(payload.get('role') or '').strip().lower()
    if role not in {'owner', 'admin', 'editor', 'viewer'}:
        raise HTTPException(status_code=400, detail='invalid role')
    membership = session.scalar(
        select(Membership).where(
            Membership.id == member_id,
            Membership.tenant_id == actor.tenant_id
        )
    )
    if membership is None:
        raise HTTPException(status_code=404, detail='成员不存在')
    membership.role = role
    session.flush()
    return {'status': 'updated', 'membershipId': str(membership.id), 'role': role}


@app.delete('/api/tenants/current/members/{member_id}')
def remove_member(
    member_id: UUID,
    actor: RequestActor = Depends(require_permission('users', 'delete')),
    session: Session = Depends(session_dep)
) -> dict:
    membership = session.scalar(
        select(Membership).where(
            Membership.id == member_id,
            Membership.tenant_id == actor.tenant_id
        )
    )
    if membership is None:
        raise HTTPException(status_code=404, detail='成员不存在')
    if membership.user_id == actor.user_id:
        raise HTTPException(status_code=409, detail='不可移除当前登录用户')
    session.delete(membership)
    session.flush()
    return {'status': 'deleted'}


@app.get('/api/tenants/current/roles')
def list_roles(
    actor: RequestActor = Depends(require_permission('users', 'read')),
    session: Session = Depends(session_dep)
) -> dict:
    rows = session.scalars(
        select(Role).where(Role.tenant_id == actor.tenant_id).order_by(Role.name.asc())
    ).all()
    role_ids = [row.id for row in rows]
    perms_by_role: dict[UUID, list[dict]] = defaultdict(list)
    if role_ids:
        perms = session.scalars(select(RolePermission).where(RolePermission.role_id.in_(role_ids))).all()
        for perm in perms:
            actions = json.loads(perm.actions) if perm.actions else []
            perms_by_role[perm.role_id].append({'resource': perm.resource, 'actions': actions})
    return {
        'roles': [
            {
                'id': str(role.id),
                'name': role.name,
                'permissions': perms_by_role.get(role.id, [])
            }
            for role in rows
        ]
    }


@app.post('/api/tenants/current/roles')
def create_role(
    payload: dict,
    actor: RequestActor = Depends(require_permission('settings', 'admin')),
    session: Session = Depends(session_dep)
) -> dict:
    name = str(payload.get('name') or '').strip()
    permissions = payload.get('permissions') or []
    if not name:
        raise HTTPException(status_code=400, detail='name is required')

    role = Role(tenant_id=actor.tenant_id, name=name, permissions=json.dumps(permissions, ensure_ascii=False))
    session.add(role)
    session.flush()
    for item in permissions:
        resource = str(item.get('resource') or '').strip()
        actions = item.get('actions') or []
        if not resource:
            continue
        session.add(RolePermission(role_id=role.id, resource=resource, actions=json.dumps(actions, ensure_ascii=False)))
    session.flush()
    return {'status': 'created', 'roleId': str(role.id)}


@app.put('/api/tenants/current/roles/{role_id}')
def update_role(
    role_id: UUID,
    payload: dict,
    actor: RequestActor = Depends(require_permission('settings', 'admin')),
    session: Session = Depends(session_dep)
) -> dict:
    role = session.scalar(select(Role).where(Role.id == role_id, Role.tenant_id == actor.tenant_id))
    if role is None:
        raise HTTPException(status_code=404, detail='角色不存在')
    role.name = str(payload.get('name') or role.name)
    permissions = payload.get('permissions') or []
    role.permissions = json.dumps(permissions, ensure_ascii=False)
    rows = session.scalars(select(RolePermission).where(RolePermission.role_id == role.id)).all()
    for row in rows:
        session.delete(row)
    for item in permissions:
        resource = str(item.get('resource') or '').strip()
        actions = item.get('actions') or []
        if not resource:
            continue
        session.add(RolePermission(role_id=role.id, resource=resource, actions=json.dumps(actions, ensure_ascii=False)))
    session.flush()
    return {'status': 'updated', 'roleId': str(role.id)}


@app.delete('/api/tenants/current/roles/{role_id}')
def delete_role(
    role_id: UUID,
    actor: RequestActor = Depends(require_permission('settings', 'admin')),
    session: Session = Depends(session_dep)
) -> dict:
    role = session.scalar(select(Role).where(Role.id == role_id, Role.tenant_id == actor.tenant_id))
    if role is None:
        raise HTTPException(status_code=404, detail='角色不存在')
    rows = session.scalars(select(RolePermission).where(RolePermission.role_id == role.id)).all()
    for row in rows:
        session.delete(row)
    session.delete(role)
    session.flush()
    return {'status': 'deleted'}


@app.get('/api/billing/plans')
def billing_plans(actor: RequestActor = Depends(current_actor), session: Session = Depends(session_dep)) -> dict:
    _ = actor
    rows = list_active_plans(session)
    return {
        'plans': [
            {
                'id': str(plan.id),
                'code': plan.code,
                'name': plan.name,
                'priceMonthly': plan.price_monthly,
                'currency': plan.currency,
                'monthlyReadQuota': plan.monthly_read_quota,
                'monthlyGenerateQuota': plan.monthly_generate_quota,
                'features': plan.features
            }
            for plan in rows
        ]
    }


@app.post('/api/billing/checkout')
def billing_checkout(
    payload: dict,
    actor: RequestActor = Depends(require_permission('billing', 'write')),
    session: Session = Depends(session_dep)
) -> dict:
    provider = str(payload.get('provider') or '').lower()
    plan_code = str(payload.get('planCode') or '')
    try:
        return create_checkout(session, tenant_id=actor.tenant_id, provider=provider, plan_code=plan_code)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post('/api/billing/webhooks/stripe')
def billing_webhook_stripe(payload: dict, session: Session = Depends(session_dep)) -> dict:
    try:
        return apply_webhook_event(session, provider='stripe', payload=payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post('/api/billing/webhooks/alipay')
def billing_webhook_alipay(payload: dict, session: Session = Depends(session_dep)) -> dict:
    try:
        return apply_webhook_event(session, provider='alipay', payload=payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post('/api/billing/webhooks/wechat')
def billing_webhook_wechat(payload: dict, session: Session = Depends(session_dep)) -> dict:
    try:
        return apply_webhook_event(session, provider='wechat', payload=payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get('/api/billing/subscription')
def billing_subscription(
    actor: RequestActor = Depends(current_actor),
    session: Session = Depends(session_dep)
) -> dict:
    sub = get_tenant_subscription(session, actor.tenant_id)
    if sub is None:
        return {'subscription': None}
    return {
        'subscription': {
            'id': str(sub.id),
            'provider': sub.provider.value,
            'status': sub.status.value,
            'planId': str(sub.plan_id) if sub.plan_id else None,
            'currentPeriodStart': sub.current_period_start.isoformat() if sub.current_period_start else None,
            'currentPeriodEnd': sub.current_period_end.isoformat() if sub.current_period_end else None
        }
    }


@app.get('/api/entitlements/current')
def current_entitlement(
    actor: RequestActor = Depends(current_actor),
    session: Session = Depends(session_dep)
) -> dict:
    snap = snapshot(session, actor.tenant_id)
    return {
        'entitlement': {
            'planCode': snap.plan_code,
            'status': snap.status,
            'monthlyReadQuota': snap.monthly_read_quota,
            'monthlyGenerateQuota': snap.monthly_generate_quota,
            'usedRead': snap.used_read,
            'usedGenerate': snap.used_generate,
            'allowedCourses': snap.allowed_courses
        }
    }


@app.put('/api/entitlements/current/course-scopes')
def update_entitlement_course_scopes(
    payload: dict,
    actor: RequestActor = Depends(require_permission('settings', 'write')),
    session: Session = Depends(session_dep)
) -> dict:
    if actor.role not in {'owner', 'admin'}:
        raise HTTPException(status_code=403, detail='仅 owner/admin 可修改课程授权范围')
    entitlement = get_or_create_entitlement(session, actor.tenant_id)
    raw_ids = payload.get('courseIds') or []
    course_ids: list[UUID] = []
    for item in raw_ids:
        try:
            course_ids.append(UUID(str(item)))
        except Exception:
            continue
    replace_course_scopes(session, entitlement.id, course_ids)
    return {'status': 'saved', 'count': len(course_ids)}


@app.post('/api/scan', response_model=ScanResponse)
def scan(
    actor: RequestActor = Depends(require_permission('settings', 'write')),
    session: Session = Depends(session_dep)
) -> ScanResponse:
    progress_key = _scan_progress_key(actor.tenant_id)
    existing = _read_scan_progress(actor.tenant_id)
    if existing.get('status') == 'RUNNING':
        raise HTTPException(status_code=409, detail='目录扫描正在进行中，请稍候')

    started_at = datetime.utcnow()
    start_monotonic = time.monotonic()
    progress = {
        'status': 'RUNNING',
        'phase': 'discover',
        'message': '正在初始化扫描任务',
        'startedAt': started_at.isoformat(),
        'finishedAt': None,
        'elapsedSeconds': 0,
        'totalCategories': 0,
        'scannedCategories': 0,
        'totalCourses': 0,
        'scannedCourses': 0
    }
    _write_scan_progress(actor.tenant_id, progress)

    def report(update: dict[str, int | str]) -> None:
        progress.update(update)
        progress['elapsedSeconds'] = max(0, int(time.monotonic() - start_monotonic))
        _write_scan_progress(actor.tenant_id, progress)

    SCAN_COUNTER.inc()
    try:
        stats = run_scan(session, settings.source_root, on_progress=report)
    except Exception as exc:
        progress.update(
            {
                'status': 'FAILED',
                'phase': 'failed',
                'message': f'扫描失败: {exc}',
                'finishedAt': datetime.utcnow().isoformat()
            }
        )
        progress['elapsedSeconds'] = max(0, int(time.monotonic() - start_monotonic))
        redis_client.set(progress_key, json.dumps(progress, ensure_ascii=False), ex=_SCAN_PROGRESS_TTL_SECONDS)
        raise

    progress.update(
        {
            'status': 'COMPLETED',
            'phase': 'done',
            'message': '扫描完成',
            'finishedAt': datetime.utcnow().isoformat(),
            'totalCategories': int(progress.get('totalCategories', 0) or stats.get('categories', 0)),
            'scannedCategories': int(progress.get('scannedCategories', 0) or stats.get('categories', 0)),
            'totalCourses': int(progress.get('totalCourses', 0) or stats.get('courses', 0)),
            'scannedCourses': int(progress.get('scannedCourses', 0) or stats.get('courses', 0))
        }
    )
    progress['elapsedSeconds'] = max(0, int(time.monotonic() - start_monotonic))
    redis_client.set(progress_key, json.dumps(progress, ensure_ascii=False), ex=_SCAN_PROGRESS_TTL_SECONDS)
    return ScanResponse(**stats)


@app.get('/api/scan/progress', response_model=ScanProgressResponse)
def scan_progress(
    actor: RequestActor = Depends(require_permission('library', 'read'))
) -> ScanProgressResponse:
    payload = _read_scan_progress(actor.tenant_id)
    if not payload:
        return ScanProgressResponse(
            status='IDLE',
            phase='idle',
            message='暂无扫描任务'
        )
    return ScanProgressResponse(**payload)


@app.get('/api/library/tree', response_model=LibraryTreeResponse)
def library_tree(
    actor: RequestActor = Depends(require_permission('library', 'read')),
    session: Session = Depends(session_dep)
) -> LibraryTreeResponse:
    categories = session.scalars(
        select(Category).where(Category.tenant_id == actor.tenant_id).order_by(Category.sort_order, Category.name)
    ).all()

    category_data: list[CategoryTree] = []
    for category in categories:
        courses = session.scalars(
            select(Course).where(
                Course.category_id == category.id,
                Course.tenant_id == actor.tenant_id
            ).order_by(Course.name)
        ).all()

        course_data = []
        for course in courses:
            sections = session.scalars(
                select(Section).where(
                    Section.course_id == course.id,
                    Section.tenant_id == actor.tenant_id
                ).order_by(Section.order_no)
            ).all()

            section_data = []
            for section in sections:
                lectures = session.scalars(
                    select(Lecture).where(
                        Lecture.section_id == section.id,
                        Lecture.tenant_id == actor.tenant_id
                    ).order_by(Lecture.order_no)
                ).all()

                lecture_data = [
                    LectureTree(
                        id=lecture.id,
                        title=lecture.title,
                        titleZh=lecture.title_zh or lecture.title,
                        orderNo=lecture.order_no,
                        status=lecture.status,
                        hasCache=bool(lecture.generated_content)
                    )
                    for lecture in lectures
                ]

                section_data.append(
                    SectionTree(
                        id=section.id,
                        title=section.title,
                        titleZh=section.title_zh or section.title,
                        orderNo=section.order_no,
                        lectures=lecture_data
                    )
                )

            course_data.append(
                {
                    'id': course.id,
                    'name': course.name,
                    'status': course.status,
                    'sections': section_data
                }
            )

        category_data.append(
            CategoryTree(
                id=category.id,
                name=category.name,
                path=category.directory_path,
                courses=course_data
            )
        )

    return LibraryTreeResponse(categories=category_data)


@app.get('/api/courses/{course_id}', response_model=CourseDetailResponse)
def course_detail(
    course_id: UUID,
    actor: RequestActor = Depends(require_permission('library', 'read')),
    session: Session = Depends(session_dep)
) -> CourseDetailResponse:
    course = session.scalar(select(Course).where(Course.id == course_id, Course.tenant_id == actor.tenant_id))
    if course is None:
        raise HTTPException(status_code=404, detail='Course not found')
    _ensure_course_entitlement_or_raise(session, actor, course.id)

    category = session.scalar(select(Category).where(Category.id == course.category_id, Category.tenant_id == actor.tenant_id))
    if category is None:
        raise HTTPException(status_code=404, detail='Category not found')
    localize_course_records(session, course)

    sections = session.scalars(
        select(Section).where(
            Section.course_id == course.id,
            Section.tenant_id == actor.tenant_id
        ).order_by(Section.order_no)
    ).all()

    section_data: list[SectionTree] = []
    for section in sections:
        lectures = session.scalars(
            select(Lecture).where(
                Lecture.section_id == section.id,
                Lecture.tenant_id == actor.tenant_id
            ).order_by(Lecture.order_no)
        ).all()
        lecture_data = [
            LectureTree(
                id=lecture.id,
                title=lecture.title,
                titleZh=lecture.title_zh or lecture.title,
                orderNo=lecture.order_no,
                status=lecture.status,
                hasCache=bool(lecture.generated_content)
            )
            for lecture in lectures
        ]
        section_data.append(
            SectionTree(
                id=section.id,
                title=section.title,
                titleZh=section.title_zh or section.title,
                orderNo=section.order_no,
                lectures=lecture_data
            )
        )

    return CourseDetailResponse(
        id=course.id,
        name=course.name,
        status=course.status,
        categoryId=category.id,
        categoryName=category.name,
        fullScriptPath=course.full_script_path,
        outlineSource=course.outline_source,
        overviewMarkdown=course.overview_markdown,
        overviewMarkdownZh=course.overview_markdown_zh,
        sections=section_data
    )


@app.put('/api/courses/{course_id}/overview')
def update_course_overview(
    course_id: UUID,
    payload: CourseOverviewUpdateRequest,
    request: Request,
    actor: RequestActor = Depends(require_permission('library', 'write')),
    session: Session = Depends(session_dep)
) -> dict:
    _ = request
    course = session.scalar(select(Course).where(Course.id == course_id, Course.tenant_id == actor.tenant_id))
    if course is None:
        raise HTTPException(status_code=404, detail='Course not found')
    if actor.role not in _EDIT_ROLES:
        raise HTTPException(status_code=403, detail='当前角色无编辑权限')
    if (course.status or '').upper() in _READONLY_COURSE_STATUS:
        raise HTTPException(status_code=409, detail='课程已发布，当前为只读状态')

    overview = (payload.overviewMarkdownZh or '').strip()
    if not overview:
        raise HTTPException(status_code=400, detail='overviewMarkdownZh is required')

    course.overview_markdown_zh = overview
    course.updated_at = datetime.utcnow()
    session.flush()
    return {
        'status': 'saved',
        'courseId': str(course.id),
        'updatedAt': course.updated_at.isoformat()
    }


@app.put('/api/courses/{course_id}/outline')
def update_course_outline(
    course_id: UUID,
    payload: CourseOutlineUpdateRequest,
    request: Request,
    actor: RequestActor = Depends(require_permission('library', 'write')),
    session: Session = Depends(session_dep)
) -> dict:
    _ = request
    course = session.scalar(select(Course).where(Course.id == course_id, Course.tenant_id == actor.tenant_id))
    if course is None:
        raise HTTPException(status_code=404, detail='Course not found')
    if actor.role not in _EDIT_ROLES:
        raise HTTPException(status_code=403, detail='当前角色无编辑权限')
    if (course.status or '').upper() in _READONLY_COURSE_STATUS:
        raise HTTPException(status_code=409, detail='课程已发布，当前为只读状态')

    section_rows = session.scalars(
        select(Section).where(Section.course_id == course.id, Section.tenant_id == actor.tenant_id)
    ).all()
    section_map = {section.id: section for section in section_rows}
    lecture_rows = session.scalars(
        select(Lecture).where(Lecture.course_id == course.id, Lecture.tenant_id == actor.tenant_id)
    ).all()
    lecture_map = {lecture.id: lecture for lecture in lecture_rows}

    section_updated = 0
    lecture_updated = 0

    for incoming_section in payload.sections:
        section = section_map.get(incoming_section.id)
        if section is None:
            continue

        next_title_zh = (incoming_section.titleZh or '').strip()
        if next_title_zh and section.title_zh != next_title_zh:
            section.title_zh = next_title_zh
            section.updated_at = datetime.utcnow()
            section_updated += 1

        for incoming_lecture in incoming_section.lectures:
            lecture = lecture_map.get(incoming_lecture.id)
            if lecture is None or lecture.section_id != section.id:
                continue
            next_lecture_zh = (incoming_lecture.titleZh or '').strip()
            if next_lecture_zh and lecture.title_zh != next_lecture_zh:
                lecture.title_zh = next_lecture_zh
                lecture.updated_at = datetime.utcnow()
                lecture_updated += 1

    if section_updated > 0 or lecture_updated > 0:
        course.updated_at = datetime.utcnow()
    session.flush()
    return {
        'status': 'saved',
        'courseId': str(course.id),
        'sectionUpdated': section_updated,
        'lectureUpdated': lecture_updated,
        'updatedAt': course.updated_at.isoformat() if course.updated_at else datetime.utcnow().isoformat()
    }


@app.post('/api/courses/{course_id}/overview/regenerate')
def regenerate_course_overview_endpoint(
    course_id: UUID,
    request: Request,
    actor: RequestActor = Depends(require_permission('library', 'write')),
    session: Session = Depends(session_dep)
) -> dict:
    _ = request
    course = session.scalar(select(Course).where(Course.id == course_id, Course.tenant_id == actor.tenant_id))
    if course is None:
        raise HTTPException(status_code=404, detail='Course not found')
    if actor.role not in _EDIT_ROLES:
        raise HTTPException(status_code=403, detail='当前角色无编辑权限')
    if (course.status or '').upper() in _READONLY_COURSE_STATUS:
        raise HTTPException(status_code=409, detail='课程已发布，当前为只读状态')

    overview_zh = regenerate_course_overview(session, course, use_cache=False)
    if not overview_zh:
        raise HTTPException(status_code=400, detail='当前课程缺少可重生成的简介原文')

    return {
        'status': 'regenerated',
        'courseId': str(course.id),
        'overviewMarkdownZh': overview_zh,
        'updatedAt': course.updated_at.isoformat() if course.updated_at else datetime.utcnow().isoformat()
    }


@app.post('/api/courses/{course_id}/outline/regenerate')
def regenerate_course_outline_endpoint(
    course_id: UUID,
    request: Request,
    actor: RequestActor = Depends(require_permission('library', 'write')),
    session: Session = Depends(session_dep)
) -> dict:
    _ = request
    course = session.scalar(select(Course).where(Course.id == course_id, Course.tenant_id == actor.tenant_id))
    if course is None:
        raise HTTPException(status_code=404, detail='Course not found')
    if actor.role not in _EDIT_ROLES:
        raise HTTPException(status_code=403, detail='当前角色无编辑权限')
    if (course.status or '').upper() in _READONLY_COURSE_STATUS:
        raise HTTPException(status_code=409, detail='课程已发布，当前为只读状态')

    section_updated, lecture_updated = regenerate_course_outline(session, course, use_cache=False)
    return {
        'status': 'regenerated',
        'courseId': str(course.id),
        'sectionUpdated': section_updated,
        'lectureUpdated': lecture_updated,
        'updatedAt': course.updated_at.isoformat() if course.updated_at else datetime.utcnow().isoformat()
    }


@app.get('/api/lectures/{lecture_id}', response_model=LectureContentResponse)
def get_lecture(
    lecture_id: UUID,
    actor: RequestActor = Depends(require_permission('library', 'read')),
    session: Session = Depends(session_dep)
) -> LectureContentResponse:
    lecture = session.scalar(select(Lecture).where(Lecture.id == lecture_id, Lecture.tenant_id == actor.tenant_id))
    if lecture is None:
        raise HTTPException(status_code=404, detail='Lecture not found')
    _ensure_course_entitlement_or_raise(session, actor, lecture.course_id)
    if not _is_super_actor(actor):
        read_meter_key = f'quota:read:{actor.tenant_id}:{lecture.id}'
        should_charge_read_quota = bool(
            redis_client.set(read_meter_key, '1', nx=True, ex=_READ_QUOTA_DEDUPE_SECONDS)
        )
        if should_charge_read_quota:
            try:
                _consume_metric_or_raise(session, actor, 'read')
            except HTTPException:
                redis_client.delete(read_meter_key)
                raise

    latest_run = session.scalar(
        select(AgentRun).where(
            AgentRun.tenant_id == actor.tenant_id,
            AgentRun.lecture_id == lecture.id
        ).order_by(desc(AgentRun.created_at))
    )
    has_active_run = False
    active_status: str | None = None
    if latest_run:
        normalized_stage = _normalize_stage_node_id(latest_run.stage)
        if latest_run.status == JobStatus.RUNNING:
            if is_active_job(str(latest_run.id)):
                has_active_run = True
                active_status = JobStatus.RUNNING.value
            else:
                activity_at = latest_run.last_action_at or latest_run.started_at or latest_run.updated_at or latest_run.created_at
                if datetime.utcnow() - activity_at <= timedelta(seconds=_RUNNING_GRACE_SECONDS):
                    has_active_run = True
                    active_status = JobStatus.RUNNING.value
                else:
                    latest_run.status = JobStatus.FAILED
                    latest_run.stage = 'WORKER_LOST'
                    latest_run.message = '任务执行中断（Worker 已离线或异常退出），请重新生成'
                    latest_run.finished_at = latest_run.finished_at or datetime.utcnow()
                    latest_run.last_action_at = datetime.utcnow()
                    append_run_event(session, latest_run, node_id='worker_lost', level='error', message=latest_run.message)
                    session.flush()
        elif latest_run.status == JobStatus.QUEUED and normalized_stage != 'queue_paused':
            has_active_run = is_active_job(str(latest_run.id))
            if has_active_run:
                active_status = JobStatus.QUEUED.value
            else:
                latest_run.status = JobStatus.FAILED
                latest_run.stage = latest_run.stage or 'WORKER_LOST'
                latest_run.message = '任务队列记录已丢失，请重新生成'
                latest_run.finished_at = latest_run.finished_at or datetime.utcnow()
                latest_run.last_action_at = datetime.utcnow()
                session.flush()
    if active_status:
        resolved_status = active_status
    elif lecture.generated_content:
        resolved_status = (
            lecture.status
            if lecture.status not in {JobStatus.QUEUED.value, JobStatus.RUNNING.value, 'READY'}
            else JobStatus.PASSED.value
        )
    else:
        resolved_status = 'READY'

    latest_version = session.scalar(
        select(ChapterCacheVersion)
        .where(ChapterCacheVersion.lecture_id == lecture.id)
        .order_by(desc(ChapterCacheVersion.version_no))
    )
    generation_meta = LectureGenerationMeta(
        versionNo=latest_version.version_no if latest_version else None,
        versionCreatedAt=latest_version.created_at if latest_version else None,
        lastGeneratedAt=latest_version.created_at if latest_version else None,
        lastRegeneratedAt=(
            latest_version.created_at
            if latest_version and latest_version.version_no and latest_version.version_no > 1
            else None
        ),
        contentUpdatedAt=lecture.updated_at
    )

    if lecture.source_hash:
        redis_key = lecture_cache_key(
            str(lecture.course_id),
            str(lecture.section_id),
            str(lecture.id),
            lecture.source_hash,
            lecture.prompt_version,
            lecture.model_profile
        )
        cached = get_lecture_cache(redis_client, redis_key)
        if cached:
            cached_markdown = strip_book_navigation(str(cached.get('markdown') or ''))
            if not cached_markdown.strip():
                cached = None
            else:
                quality_result = evaluate_markdown(cached_markdown) if cached_markdown else None
                cost_payload = cached.get('cost') if isinstance(cached.get('cost'), dict) else {}
                expected_status = (
                    JobStatus.PASSED.value if quality_result and quality_result.passed else JobStatus.NEEDS_REVIEW.value
                ) if quality_result else str(cached.get('status') or 'READY')

                if quality_result and not has_active_run:
                    if lecture.status != expected_status or abs((lecture.quality_score or 0.0) - quality_result.score) > 1e-9:
                        lecture.status = expected_status
                        lecture.quality_score = quality_result.score
                        lecture.generated_content = cached_markdown
                        lecture.updated_at = datetime.utcnow()
                        session.flush()

                return LectureContentResponse(
                    lectureId=lecture.id,
                    status=active_status or expected_status,
                    fromCache=True,
                    markdown=cached_markdown or None,
                    quality=QualityGateResult(
                        passed=bool(quality_result and quality_result.passed),
                        score=float(quality_result.score if quality_result else 0.0),
                        issues=list(quality_result.issues if quality_result else []),
                        hints=[
                            {'issue': hint.issue, 'snippet': hint.snippet, 'locatable': hint.locatable}
                            for hint in (quality_result.hints if quality_result else [])
                        ],
                        needsReview=bool(quality_result and quality_result.needs_review)
                    ) if cached_markdown else None,
                    cost=CostBreakdown(
                        tokenIn=int(cost_payload.get('tokenIn', 0)),
                        tokenOut=int(cost_payload.get('tokenOut', 0)),
                        estimatedUsd=float(cost_payload.get('estimatedUsd', 0.0)),
                        modelProfile=str(cost_payload.get('modelProfile', lecture.model_profile))
                    ) if cached_markdown else None,
                    generation=generation_meta
                )

    version = latest_version

    if version:
        normalized_markdown = strip_book_navigation(version.markdown_content)
        if not normalized_markdown.strip():
            version = None
        elif normalized_markdown != version.markdown_content:
            version.markdown_content = normalized_markdown
            lecture.generated_content = normalized_markdown
            lecture.updated_at = datetime.utcnow()
            session.flush()
        if version is not None:
            quality_result = evaluate_markdown(normalized_markdown)
            expected_status = JobStatus.PASSED if quality_result.passed else JobStatus.NEEDS_REVIEW
            if lecture.source_hash != version.source_hash:
                lecture.source_hash = version.source_hash
            if version.status != expected_status or abs((version.quality_score or 0.0) - quality_result.score) > 1e-9:
                version.status = expected_status
                version.quality_score = quality_result.score
                lecture.status = expected_status.value
                lecture.quality_score = quality_result.score
                lecture.updated_at = datetime.utcnow()
                session.flush()
            elif lecture.updated_at is None:
                lecture.updated_at = datetime.utcnow()
                session.flush()

            if lecture.source_hash:
                warm_key = lecture_cache_key(
                    str(lecture.course_id),
                    str(lecture.section_id),
                    str(lecture.id),
                    lecture.source_hash,
                    lecture.prompt_version,
                    lecture.model_profile
                )
                set_lecture_cache(
                    redis_client,
                    warm_key,
                    {
                        'lectureId': str(lecture.id),
                        'status': (resolved_status if has_active_run else version.status.value),
                        'fromCache': True,
                        'markdown': normalized_markdown,
                        'quality': {
                            'passed': quality_result.passed,
                            'score': quality_result.score,
                            'issues': quality_result.issues,
                            'hints': [
                                {'issue': hint.issue, 'snippet': hint.snippet, 'locatable': hint.locatable}
                                for hint in quality_result.hints
                            ],
                            'needsReview': quality_result.needs_review
                        },
                        'cost': {
                            'tokenIn': version.token_in,
                            'tokenOut': version.token_out,
                            'estimatedUsd': version.cost_usd,
                            'modelProfile': version.model_profile
                        }
                    }
                )

            return LectureContentResponse(
                lectureId=lecture.id,
                status=resolved_status if has_active_run else version.status.value,
                fromCache=False,
                markdown=normalized_markdown,
                quality=QualityGateResult(
                    passed=quality_result.passed,
                    score=quality_result.score,
                    issues=quality_result.issues,
                    hints=[
                        {'issue': hint.issue, 'snippet': hint.snippet, 'locatable': hint.locatable}
                        for hint in quality_result.hints
                    ],
                    needsReview=quality_result.needs_review
                ),
                cost=CostBreakdown(
                    tokenIn=version.token_in,
                    tokenOut=version.token_out,
                    estimatedUsd=version.cost_usd,
                    modelProfile=version.model_profile
                ),
                generation=LectureGenerationMeta(
                    versionNo=version.version_no,
                    versionCreatedAt=version.created_at,
                    lastGeneratedAt=version.created_at,
                    lastRegeneratedAt=version.created_at if version.version_no > 1 else None,
                    contentUpdatedAt=lecture.updated_at
                )
            )

    normalized_generated = strip_book_navigation(lecture.generated_content or '')
    if lecture.generated_content and normalized_generated != lecture.generated_content:
        lecture.generated_content = normalized_generated
        lecture.updated_at = datetime.utcnow()
        session.flush()

    quality_result = evaluate_markdown(normalized_generated) if normalized_generated else None
    if quality_result and not has_active_run:
        expected_status = JobStatus.PASSED if quality_result.passed else JobStatus.NEEDS_REVIEW
        if lecture.status != expected_status.value or abs((lecture.quality_score or 0.0) - quality_result.score) > 1e-9:
            lecture.status = expected_status.value
            lecture.quality_score = quality_result.score
            lecture.updated_at = datetime.utcnow()
            session.flush()

    if active_status:
        final_status = active_status
    elif normalized_generated:
        if quality_result:
            final_status = JobStatus.PASSED.value if quality_result.passed else JobStatus.NEEDS_REVIEW.value
        else:
            final_status = (
                lecture.status
                if lecture.status not in {JobStatus.QUEUED.value, JobStatus.RUNNING.value, 'READY'}
                else JobStatus.PASSED.value
            )
    else:
        final_status = 'READY'

    if lecture.source_hash and normalized_generated:
        warm_key = lecture_cache_key(
            str(lecture.course_id),
            str(lecture.section_id),
            str(lecture.id),
            lecture.source_hash,
            lecture.prompt_version,
            lecture.model_profile
        )
        set_lecture_cache(
            redis_client,
            warm_key,
            {
                'lectureId': str(lecture.id),
                'status': final_status,
                'fromCache': True,
                'markdown': normalized_generated,
                'quality': {
                    'passed': quality_result.passed if quality_result else False,
                    'score': quality_result.score if quality_result else 0.0,
                    'issues': quality_result.issues if quality_result else [],
                    'hints': [
                        {'issue': hint.issue, 'snippet': hint.snippet, 'locatable': hint.locatable}
                        for hint in (quality_result.hints if quality_result else [])
                    ],
                    'needsReview': quality_result.needs_review if quality_result else False
                },
                'cost': {
                    'tokenIn': 0,
                    'tokenOut': 0,
                    'estimatedUsd': 0.0,
                    'modelProfile': lecture.model_profile
                }
            }
        )

    return LectureContentResponse(
        lectureId=lecture.id,
        status=final_status,
        fromCache=False,
        markdown=normalized_generated or None,
        quality=QualityGateResult(
            passed=quality_result.passed,
            score=quality_result.score,
            issues=quality_result.issues,
            hints=[
                {'issue': hint.issue, 'snippet': hint.snippet, 'locatable': hint.locatable}
                for hint in quality_result.hints
            ],
            needsReview=quality_result.needs_review
        ) if normalized_generated else None,
        cost=CostBreakdown(
            tokenIn=0,
            tokenOut=0,
            estimatedUsd=0.0,
            modelProfile=lecture.model_profile
        ) if normalized_generated else None,
        generation=generation_meta
    )


@app.get('/api/lectures/{lecture_id}/download')
def download_lecture(
    lecture_id: UUID,
    format: str = Query(default='pdf', pattern='^(pdf|md)$'),
    actor: RequestActor = Depends(require_permission('export', 'read')),
    session: Session = Depends(session_dep)
) -> FileResponse:
    lecture = session.scalar(select(Lecture).where(Lecture.id == lecture_id, Lecture.tenant_id == actor.tenant_id))
    if lecture is None:
        raise HTTPException(status_code=404, detail='Lecture not found')
    _ensure_course_entitlement_or_raise(session, actor, lecture.course_id)

    output = export_lecture_file(lecture, format)
    media_type = 'application/pdf' if format == 'pdf' else 'text/markdown; charset=utf-8'
    return FileResponse(path=str(output), filename=output.name, media_type=media_type)


@app.get('/api/lectures/{lecture_id}/context')
def get_lecture_context(
    lecture_id: UUID,
    actor: RequestActor = Depends(require_permission('library', 'read')),
    session: Session = Depends(session_dep)
) -> dict:
    lecture = session.scalar(select(Lecture).where(Lecture.id == lecture_id, Lecture.tenant_id == actor.tenant_id))
    if lecture is None:
        raise HTTPException(status_code=404, detail='Lecture not found')

    course = session.scalar(select(Course).where(Course.id == lecture.course_id, Course.tenant_id == actor.tenant_id))
    section = session.scalar(select(Section).where(Section.id == lecture.section_id, Section.tenant_id == actor.tenant_id))
    if course is None or section is None:
        raise HTTPException(status_code=404, detail='Course/Section not found')
    _ensure_course_entitlement_or_raise(session, actor, lecture.course_id)
    localize_course_records(session, course)

    ordered_lectures = session.execute(
        select(Lecture.id, Lecture.title, Lecture.title_zh)
        .join(Section, Lecture.section_id == Section.id)
        .where(Lecture.course_id == lecture.course_id, Lecture.tenant_id == actor.tenant_id)
        .order_by(Section.order_no.asc(), Lecture.order_no.asc(), Lecture.created_at.asc())
    ).all()

    current_index = next(
        (index for index, row in enumerate(ordered_lectures) if row.id == lecture.id),
        -1
    )
    prev_row = ordered_lectures[current_index - 1] if current_index > 0 else None
    next_row = ordered_lectures[current_index + 1] if 0 <= current_index < len(ordered_lectures) - 1 else None

    return {
        'lectureId': str(lecture.id),
        'lectureTitle': lecture.title_zh or lecture.title,
        'lectureOrderNo': lecture.order_no,
        'sectionId': str(section.id),
        'sectionTitle': section.title_zh or section.title,
        'courseId': str(course.id),
        'courseName': course.name,
        'prevLectureId': str(prev_row.id) if prev_row else None,
        'prevLectureTitle': (prev_row.title_zh or prev_row.title) if prev_row else None,
        'nextLectureId': str(next_row.id) if next_row else None,
        'nextLectureTitle': (next_row.title_zh or next_row.title) if next_row else None
    }


@app.post('/api/lectures/{lecture_id}/save')
def save_lecture_content(
    lecture_id: UUID,
    payload: dict,
    actor: RequestActor = Depends(require_permission('library', 'write')),
    session: Session = Depends(session_dep)
) -> dict:
    lecture = session.scalar(select(Lecture).where(Lecture.id == lecture_id, Lecture.tenant_id == actor.tenant_id))
    if lecture is None:
        raise HTTPException(status_code=404, detail='Lecture not found')

    markdown = payload.get('markdown')
    if not isinstance(markdown, str) or not markdown.strip():
        raise HTTPException(status_code=400, detail='markdown is required')

    from app.models import LectureVersion

    max_version = session.scalar(
        select(func.max(LectureVersion.version_no)).where(LectureVersion.lecture_id == lecture.id)
    )
    next_version = (max_version or 0) + 1

    normalized_markdown = strip_book_navigation(markdown)
    quality_result = evaluate_markdown(normalized_markdown)
    quality_status = JobStatus.PASSED if quality_result.passed else JobStatus.NEEDS_REVIEW
    source_hash = lecture.source_hash or build_source_hash(
        normalized_markdown,
        lecture.prompt_version,
        lecture.model_profile
    )

    version = LectureVersion(
        tenant_id=actor.tenant_id,
        lecture_id=lecture.id,
        version_no=next_version,
        content=normalized_markdown
    )
    session.add(version)

    max_cache_version = session.scalar(
        select(func.max(ChapterCacheVersion.version_no)).where(ChapterCacheVersion.lecture_id == lecture.id)
    )
    next_cache_version = (max_cache_version or 0) + 1
    cache_version = ChapterCacheVersion(
        tenant_id=actor.tenant_id,
        lecture_id=lecture.id,
        version_no=next_cache_version,
        markdown_content=normalized_markdown,
        quality_score=quality_result.score,
        status=quality_status,
        source_hash=source_hash,
        prompt_version=lecture.prompt_version,
        model_profile=lecture.model_profile,
        token_in=0,
        token_out=0,
        cost_usd=0.0
    )
    session.add(cache_version)

    lecture.generated_content = normalized_markdown
    lecture.source_hash = source_hash
    lecture.quality_score = quality_result.score
    lecture.status = quality_status.value
    lecture.updated_at = datetime.utcnow()
    session.flush()

    invalidate_lecture_cache(
        redis_client,
        str(lecture.course_id),
        str(lecture.section_id),
        str(lecture.id)
    )

    return {
        'saved': True,
        'lectureId': str(lecture.id),
        'versionNo': next_version,
        'status': lecture.status,
        'qualityScore': quality_result.score,
        'issues': quality_result.issues,
        'updatedAt': lecture.updated_at.isoformat()
    }


def _rate_limit_or_raise(limit_key: str, limit: int = 6, window_seconds: int = 60) -> None:
    current = redis_client.incr(limit_key)
    if current == 1:
        redis_client.expire(limit_key, window_seconds)
    if current > limit:
        raise HTTPException(status_code=429, detail='Rate limit exceeded for this lecture')


@app.post('/api/lectures/{lecture_id}/generate', response_model=EnqueueResponse)
def generate_lecture(
    lecture_id: UUID,
    actor: RequestActor = Depends(require_permission('production', 'execute')),
    session: Session = Depends(session_dep)
) -> EnqueueResponse:
    started_at = datetime.utcnow()
    lecture = session.scalar(select(Lecture).where(Lecture.id == lecture_id, Lecture.tenant_id == actor.tenant_id))
    if lecture is None:
        raise HTTPException(status_code=404, detail='Lecture not found')
    lock_owner = str(uuid4())
    lock_acquired = _acquire_enqueue_generation_lock(actor.tenant_id, lecture.id, lock_owner)
    if not lock_acquired:
        for _ in range(10):
            active_run = _find_active_generation_run(session, actor.tenant_id, lecture.id)
            if active_run is not None:
                return EnqueueResponse(jobId=active_run.id, status=active_run.status.value)
            time.sleep(0.1)
        raise HTTPException(status_code=409, detail='同一小节已有任务提交中，请稍后重试')
    try:
        active_run = _find_active_generation_run(session, actor.tenant_id, lecture.id)
        if active_run is not None:
            return EnqueueResponse(jobId=active_run.id, status=active_run.status.value)
        _ensure_course_entitlement_or_raise(session, actor, lecture.course_id)
        _consume_metric_or_raise(session, actor, 'generate')

        _rate_limit_or_raise(f'rl:generate:{lecture_id}')
        invalidate_lecture_cache(
            redis_client,
            str(lecture.course_id),
            str(lecture.section_id),
            str(lecture.id)
        )

        run = AgentRun(
            tenant_id=actor.tenant_id,
            run_type='GENERATE_LECTURE',
            lecture_id=lecture.id,
            course_id=lecture.course_id,
            stage='QUEUE_PENDING',
            status=JobStatus.QUEUED,
            message='任务已入队，等待 Worker 执行',
            result_snapshot={'force': False, 'priority': 'high'},
            last_action_at=datetime.utcnow()
        )
        session.add(run)
        session.flush()
        append_run_event(
            session,
            run,
            node_id='scheduler',
            message=f'任务已创建: {run.run_type}'
        )
        append_run_event(
            session,
            run,
            node_id='queue_pending',
            message='任务已入队，等待 Worker 执行'
        )
        enqueue_generation(str(run.id), force=False, priority='high')
        GENERATE_COUNTER.inc()
        GENERATE_LATENCY.observe((datetime.utcnow() - started_at).total_seconds())

        return EnqueueResponse(jobId=run.id, status=run.status.value)
    finally:
        _release_enqueue_generation_lock(actor.tenant_id, lecture.id, lock_owner)


@app.post('/api/lectures/{lecture_id}/regenerate', response_model=EnqueueResponse)
def regenerate_lecture(
    lecture_id: UUID,
    actor: RequestActor = Depends(require_permission('production', 'execute')),
    session: Session = Depends(session_dep)
) -> EnqueueResponse:
    lecture = session.scalar(select(Lecture).where(Lecture.id == lecture_id, Lecture.tenant_id == actor.tenant_id))
    if lecture is None:
        raise HTTPException(status_code=404, detail='Lecture not found')
    lock_owner = str(uuid4())
    lock_acquired = _acquire_enqueue_generation_lock(actor.tenant_id, lecture.id, lock_owner)
    if not lock_acquired:
        for _ in range(10):
            active_run = _find_active_generation_run(session, actor.tenant_id, lecture.id)
            if active_run is not None:
                return EnqueueResponse(jobId=active_run.id, status=active_run.status.value)
            time.sleep(0.1)
        raise HTTPException(status_code=409, detail='同一小节已有任务提交中，请稍后重试')
    try:
        active_run = _find_active_generation_run(session, actor.tenant_id, lecture.id)
        if active_run is not None:
            return EnqueueResponse(jobId=active_run.id, status=active_run.status.value)
        _ensure_course_entitlement_or_raise(session, actor, lecture.course_id)
        _consume_metric_or_raise(session, actor, 'generate')
        invalidate_lecture_cache(
            redis_client,
            str(lecture.course_id),
            str(lecture.section_id),
            str(lecture.id)
        )

        run = AgentRun(
            tenant_id=actor.tenant_id,
            run_type='GENERATE_LECTURE',
            lecture_id=lecture.id,
            course_id=lecture.course_id,
            stage='QUEUE_PENDING',
            status=JobStatus.QUEUED,
            message='重生成任务已入队，等待 Worker 执行',
            result_snapshot={'force': True, 'priority': 'high'},
            last_action_at=datetime.utcnow()
        )
        session.add(run)
        session.flush()
        append_run_event(
            session,
            run,
            node_id='scheduler',
            message=f'任务已创建: {run.run_type}'
        )
        append_run_event(
            session,
            run,
            node_id='queue_pending',
            message='重生成任务已入队，等待 Worker 执行'
        )
        enqueue_generation(str(run.id), force=True, priority='high')

        return EnqueueResponse(jobId=run.id, status=run.status.value)
    finally:
        _release_enqueue_generation_lock(actor.tenant_id, lecture.id, lock_owner)


@app.post('/api/courses/{course_id}/generate-batch', response_model=EnqueueResponse)
def generate_batch(
    course_id: UUID,
    actor: RequestActor = Depends(require_permission('production', 'execute')),
    session: Session = Depends(session_dep)
) -> EnqueueResponse:
    course = session.scalar(select(Course).where(Course.id == course_id, Course.tenant_id == actor.tenant_id))
    if course is None:
        raise HTTPException(status_code=404, detail='Course not found')
    _ensure_course_entitlement_or_raise(session, actor, course.id)

    run = AgentRun(
        tenant_id=actor.tenant_id,
        run_type='GENERATE_BATCH',
        course_id=course.id,
        stage='QUEUE_PENDING',
        status=JobStatus.QUEUED,
        message='批量任务已入队，等待 Worker 执行',
        result_snapshot={'force': False},
        last_action_at=datetime.utcnow()
    )
    session.add(run)
    session.flush()
    append_run_event(
        session,
        run,
        node_id='scheduler',
        message=f'任务已创建: {run.run_type}'
    )
    append_run_event(
        session,
        run,
        node_id='queue_pending',
        message='批量任务已入队，等待 Worker 执行'
    )
    enqueue_batch(str(run.id))

    return EnqueueResponse(jobId=run.id, status=run.status.value)


@app.post('/api/export', response_model=EnqueueResponse)
def export_content(
    payload: ExportRequest,
    actor: RequestActor = Depends(require_permission('export', 'write')),
    session: Session = Depends(session_dep)
) -> EnqueueResponse:
    if not payload.lectureId and not payload.courseId:
        raise HTTPException(status_code=400, detail='Either lectureId or courseId is required')

    if payload.lectureId:
        lecture = session.scalar(
            select(Lecture).where(Lecture.id == payload.lectureId, Lecture.tenant_id == actor.tenant_id)
        )
        if lecture is None:
            raise HTTPException(status_code=404, detail='Lecture not found')
        _ensure_course_entitlement_or_raise(session, actor, lecture.course_id)
    if payload.courseId:
        course = session.scalar(
            select(Course).where(Course.id == payload.courseId, Course.tenant_id == actor.tenant_id)
        )
        if course is None:
            raise HTTPException(status_code=404, detail='Course not found')
        _ensure_course_entitlement_or_raise(session, actor, course.id)

    export_job = ExportJob(
        tenant_id=actor.tenant_id,
        lecture_id=payload.lectureId,
        course_id=payload.courseId,
        export_format=payload.format,
        status=JobStatus.QUEUED
    )
    session.add(export_job)
    session.flush()
    enqueue_export(str(export_job.id))

    return EnqueueResponse(jobId=export_job.id, status=export_job.status.value)


@app.get('/api/jobs', response_model=JobsResponse)
def list_jobs(
    actor: RequestActor = Depends(require_permission('production', 'read')),
    session: Session = Depends(session_dep)
) -> JobsResponse:
    run_jobs = session.scalars(
        select(AgentRun).where(AgentRun.tenant_id == actor.tenant_id).order_by(desc(AgentRun.updated_at)).limit(80)
    ).all()
    export_jobs = session.scalars(
        select(ExportJob).where(ExportJob.tenant_id == actor.tenant_id).order_by(desc(ExportJob.updated_at)).limit(20)
    ).all()

    summaries: list[JobSummary] = []
    for run in run_jobs:
        summaries.append(
            JobSummary(
                id=run.id,
                type=run.run_type,
                status=run.status.value,
                lectureId=run.lecture_id,
                courseId=run.course_id,
                message=run.message,
                createdAt=run.created_at,
                updatedAt=run.updated_at
            )
        )

    for job in export_jobs:
        summaries.append(
            JobSummary(
                id=job.id,
                type='EXPORT',
                status=job.status.value,
                lectureId=job.lecture_id,
                courseId=job.course_id,
                message=job.message,
                createdAt=job.created_at,
                updatedAt=job.updated_at
            )
        )

    summaries.sort(key=lambda item: item.updatedAt, reverse=True)
    return JobsResponse(jobs=summaries[:100])


@app.get('/api/jobs/{job_id}/stream')
async def stream_job(
    job_id: UUID,
    request: Request,
    actor: RequestActor = Depends(require_permission('production', 'read')),
    session: Session = Depends(session_dep)
) -> StreamingResponse:
    async def event_generator():
        last_payload: str | None = None
        while True:
            if await request.is_disconnected():
                break

            run = session.scalar(
                select(AgentRun).where(
                    AgentRun.id == job_id,
                    AgentRun.tenant_id == actor.tenant_id
                )
            )
            export_job = session.scalar(
                select(ExportJob).where(
                    ExportJob.id == job_id,
                    ExportJob.tenant_id == actor.tenant_id
                )
            )

            if run:
                payload = {
                    'id': str(run.id),
                    'status': run.status.value,
                    'type': run.run_type,
                    'message': run.message,
                    'updatedAt': run.updated_at.isoformat()
                }
            elif export_job:
                payload = {
                    'id': str(export_job.id),
                    'status': export_job.status.value,
                    'type': 'EXPORT',
                    'message': export_job.message,
                    'updatedAt': export_job.updated_at.isoformat(),
                    'outputPath': export_job.output_path
                }
            else:
                payload = {
                    'id': str(job_id),
                    'status': 'FAILED',
                    'type': 'UNKNOWN',
                    'message': 'job not found',
                    'updatedAt': datetime.utcnow().isoformat()
                }

            rendered = json.dumps(payload, ensure_ascii=False)
            if rendered != last_payload:
                yield f'data: {rendered}\n\n'
                last_payload = rendered

            if payload['status'] in {'PASSED', 'FAILED', 'NEEDS_REVIEW', 'CANCELED'}:
                break

            session.expire_all()
            await asyncio.sleep(1)

    return StreamingResponse(event_generator(), media_type='text/event-stream')


@app.get('/api/studio/overview')
def studio_overview(
    actor: RequestActor = Depends(require_permission('observability', 'read')),
    session: Session = Depends(session_dep)
) -> dict:
    """Aggregated system overview for the Studio dashboard."""
    from sqlalchemy import func

    # Reconcile stale queued/running runs first, so summary numbers remain accurate.
    candidate_runs = session.scalars(
        select(AgentRun)
        .where(
            AgentRun.tenant_id == actor.tenant_id,
            AgentRun.status.in_([JobStatus.QUEUED, JobStatus.RUNNING])
        )
        .order_by(desc(AgentRun.updated_at))
        .limit(200)
    ).all()
    _reconcile_stale_queued_runs(session, candidate_runs)

    queued_total = session.scalar(
        select(func.count()).select_from(AgentRun).where(
            AgentRun.tenant_id == actor.tenant_id,
            AgentRun.status == JobStatus.QUEUED
        )
    ) or 0
    paused_queued = session.scalar(
        select(func.count())
        .select_from(AgentRun)
        .where(
            AgentRun.tenant_id == actor.tenant_id,
            AgentRun.status == JobStatus.QUEUED,
            func.lower(func.coalesce(AgentRun.stage, '')) == 'queue_paused'
        )
    ) or 0
    queued = max(int(queued_total) - int(paused_queued), 0)

    running = session.scalar(
        select(func.count()).select_from(AgentRun).where(
            AgentRun.tenant_id == actor.tenant_id,
            AgentRun.status == JobStatus.RUNNING
        )
    ) or 0
    failed = session.scalar(
        select(func.count()).select_from(AgentRun).where(
            AgentRun.tenant_id == actor.tenant_id,
            AgentRun.status == JobStatus.FAILED
        )
    ) or 0

    total_courses = session.scalar(
        select(func.count()).select_from(Course).where(Course.tenant_id == actor.tenant_id)
    ) or 0
    total_lectures = session.scalar(
        select(func.count()).select_from(Lecture).where(Lecture.tenant_id == actor.tenant_id)
    ) or 0

    total_cached_chapters = session.scalar(
        select(func.count(func.distinct(ChapterCacheVersion.lecture_id)))
        .select_from(ChapterCacheVersion)
        .where(ChapterCacheVersion.tenant_id == actor.tenant_id)
    ) or 0
    cache_hit_rate = 0.0 if total_lectures == 0 else (float(total_cached_chapters) / float(total_lectures)) * 100.0

    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    today_cost = session.scalar(
        select(func.coalesce(func.sum(ChapterCacheVersion.cost_usd), 0.0))
        .where(
            ChapterCacheVersion.tenant_id == actor.tenant_id,
            ChapterCacheVersion.created_at >= today_start
        )
    ) or 0.0

    return {
        'queued': queued,
        'running': running,
        'failed': failed,
        'totalCourses': total_courses,
        'totalLectures': total_lectures,
        'totalCachedChapters': total_cached_chapters,
        'cacheHitRate': round(cache_hit_rate, 1),
        'todayCostUsd': round(float(today_cost), 2)
    }


def _utc_day_start(base: datetime | None = None) -> datetime:
    dt = base or datetime.utcnow()
    return dt.replace(hour=0, minute=0, second=0, microsecond=0)


def _iter_day_starts(start: datetime, days: int) -> list[datetime]:
    return [start + timedelta(days=offset) for offset in range(days)]


def _p95(samples: list[float]) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    index = max(0, math.ceil(len(ordered) * 0.95) - 1)
    return float(ordered[index])


@app.get('/api/observability/costs')
def observability_costs(
    days: int = 30,
    actor: RequestActor = Depends(require_permission('observability', 'read')),
    session: Session = Depends(session_dep)
) -> dict:
    window_days = max(1, min(days, 180))
    start_day = _utc_day_start() - timedelta(days=window_days - 1)

    rows = session.execute(
        select(
            func.date(ChapterCacheVersion.created_at),
            Course.name,
            func.coalesce(func.sum(ChapterCacheVersion.cost_usd), 0.0)
        )
        .select_from(ChapterCacheVersion)
        .join(Lecture, Lecture.id == ChapterCacheVersion.lecture_id)
        .join(Course, Course.id == Lecture.course_id)
        .where(
            ChapterCacheVersion.tenant_id == actor.tenant_id,
            ChapterCacheVersion.created_at >= start_day
        )
        .group_by(func.date(ChapterCacheVersion.created_at), Course.name)
        .order_by(func.date(ChapterCacheVersion.created_at), Course.name)
    ).all()

    series = [
        {
            'date': day.isoformat() if day else '',
            'course': course_name,
            'costUsd': round(float(cost_usd or 0.0), 4)
        }
        for day, course_name, cost_usd in rows
    ]

    return {
        'windowDays': window_days,
        'series': series,
        'updatedAt': datetime.utcnow().isoformat()
    }


@app.get('/api/observability/tokens')
def observability_tokens(
    days: int = 30,
    actor: RequestActor = Depends(require_permission('observability', 'read')),
    session: Session = Depends(session_dep)
) -> dict:
    window_days = max(1, min(days, 180))
    start_day = _utc_day_start() - timedelta(days=window_days - 1)
    day_list = _iter_day_starts(start_day, window_days)

    rows = session.execute(
        select(
            func.date(AgentRun.created_at),
            func.coalesce(func.sum(AgentRun.token_in), 0),
            func.coalesce(func.sum(AgentRun.token_out), 0),
            func.count(AgentRun.id)
        )
        .where(
            AgentRun.tenant_id == actor.tenant_id,
            AgentRun.created_at >= start_day,
            AgentRun.run_type.in_(['GENERATE_LECTURE', 'GENERATE_BATCH'])
        )
        .group_by(func.date(AgentRun.created_at))
        .order_by(func.date(AgentRun.created_at))
    ).all()

    token_map = {
        (day.isoformat() if day else ''): {
            'promptTokens': int(token_in or 0),
            'completionTokens': int(token_out or 0),
            'runs': int(run_count or 0)
        }
        for day, token_in, token_out, run_count in rows
    }

    series = []
    for day in day_list:
        key = day.date().isoformat()
        current = token_map.get(key, {'promptTokens': 0, 'completionTokens': 0, 'runs': 0})
        series.append(
            {
                'date': key,
                'promptTokens': current['promptTokens'],
                'completionTokens': current['completionTokens'],
                'runs': current['runs']
            }
        )

    return {
        'windowDays': window_days,
        'series': series,
        'updatedAt': datetime.utcnow().isoformat()
    }


@app.get('/api/observability/cache')
def observability_cache(
    days: int = 30,
    actor: RequestActor = Depends(require_permission('observability', 'read')),
    session: Session = Depends(session_dep)
) -> dict:
    window_days = max(1, min(days, 180))
    start_day = _utc_day_start() - timedelta(days=window_days - 1)
    day_list = _iter_day_starts(start_day, window_days)
    total_lectures = session.scalar(
        select(func.count()).select_from(Lecture).where(Lecture.tenant_id == actor.tenant_id)
    ) or 0

    first_cache_rows = session.execute(
        select(
            ChapterCacheVersion.lecture_id,
            func.min(func.date(ChapterCacheVersion.created_at))
        )
        .where(ChapterCacheVersion.tenant_id == actor.tenant_id)
        .group_by(ChapterCacheVersion.lecture_id)
    ).all()

    baseline = 0
    increments: dict[str, int] = defaultdict(int)
    start_date = start_day.date()

    for _, first_day in first_cache_rows:
        if not first_day:
            continue
        if first_day < start_date:
            baseline += 1
            continue
        key = first_day.isoformat()
        increments[key] += 1

    cached_running = baseline
    series = []
    for day in day_list:
        day_key = day.date().isoformat()
        cached_running += increments.get(day_key, 0)
        hit_rate = 0.0 if total_lectures == 0 else (cached_running / total_lectures) * 100.0
        series.append(
            {
                'date': day_key,
                'cachedLectures': cached_running,
                'totalLectures': int(total_lectures),
                'hitRate': round(hit_rate, 2)
            }
        )

    current_hit_rate = series[-1]['hitRate'] if series else 0.0
    return {
        'windowDays': window_days,
        'series': series,
        'current': {
            'cachedLectures': int(cached_running),
            'totalLectures': int(total_lectures),
            'hitRate': round(float(current_hit_rate), 2)
        },
        'updatedAt': datetime.utcnow().isoformat()
    }


@app.get('/api/observability/latency')
def observability_latency(
    days: int = 30,
    actor: RequestActor = Depends(require_permission('observability', 'read')),
    session: Session = Depends(session_dep)
) -> dict:
    window_days = max(1, min(days, 180))
    start_day = _utc_day_start() - timedelta(days=window_days - 1)
    day_list = _iter_day_starts(start_day, window_days)

    rows = session.execute(
        select(
            AgentRun.created_at,
            AgentRun.started_at,
            AgentRun.finished_at,
            AgentRun.status
        ).where(
            AgentRun.tenant_id == actor.tenant_id,
            AgentRun.created_at >= start_day,
            AgentRun.run_type.in_(['GENERATE_LECTURE', 'GENERATE_BATCH'])
        )
    ).all()

    latency_by_day: dict[str, list[float]] = defaultdict(list)
    all_latency_samples: list[float] = []
    total_runs = 0
    failed_runs = 0

    for created_at, started_at, finished_at, status in rows:
        total_runs += 1
        if status == JobStatus.FAILED:
            failed_runs += 1
        if not created_at or not started_at or not finished_at or finished_at < started_at:
            continue
        latency_ms = (finished_at - started_at).total_seconds() * 1000.0
        day_key = created_at.date().isoformat()
        latency_by_day[day_key].append(latency_ms)
        all_latency_samples.append(latency_ms)

    series = []
    for day in day_list:
        day_key = day.date().isoformat()
        samples = latency_by_day.get(day_key, [])
        avg_ms = (sum(samples) / len(samples)) if samples else 0.0
        p95_ms = _p95(samples)
        series.append(
            {
                'date': day_key,
                'avgMs': round(avg_ms, 2),
                'p95Ms': round(p95_ms, 2),
                'sampleCount': len(samples)
            }
        )

    fail_rate = 0.0 if total_runs == 0 else (failed_runs / total_runs) * 100.0
    return {
        'windowDays': window_days,
        'series': series,
        'current': {
            'p95Ms': round(_p95(all_latency_samples), 2),
            'avgMs': round((sum(all_latency_samples) / len(all_latency_samples)) if all_latency_samples else 0.0, 2),
            'failRate': round(fail_rate, 2),
            'totalRuns': total_runs,
            'failedRuns': failed_runs
        },
        'updatedAt': datetime.utcnow().isoformat()
    }


@app.get('/api/observability/summary')
def observability_summary(
    actor: RequestActor = Depends(require_permission('observability', 'read')),
    session: Session = Depends(session_dep)
) -> dict:
    now_day = _utc_day_start()
    last7_start = now_day - timedelta(days=6)
    last30_start = now_day - timedelta(days=29)

    last7_cost = session.scalar(
        select(func.coalesce(func.sum(ChapterCacheVersion.cost_usd), 0.0))
        .where(
            ChapterCacheVersion.tenant_id == actor.tenant_id,
            ChapterCacheVersion.created_at >= last7_start
        )
    ) or 0.0
    last30_cost = session.scalar(
        select(func.coalesce(func.sum(ChapterCacheVersion.cost_usd), 0.0))
        .where(
            ChapterCacheVersion.tenant_id == actor.tenant_id,
            ChapterCacheVersion.created_at >= last30_start
        )
    ) or 0.0

    cost_active_days = session.scalar(
        select(func.count(func.distinct(func.date(ChapterCacheVersion.created_at))))
        .where(
            ChapterCacheVersion.tenant_id == actor.tenant_id,
            ChapterCacheVersion.created_at >= last30_start
        )
    ) or 0
    projected_monthly = 0.0 if cost_active_days == 0 else (float(last30_cost) / float(cost_active_days)) * 30.0

    total_lectures = session.scalar(
        select(func.count()).select_from(Lecture).where(Lecture.tenant_id == actor.tenant_id)
    ) or 0
    total_cached = session.scalar(
        select(func.count(func.distinct(ChapterCacheVersion.lecture_id)))
        .select_from(ChapterCacheVersion)
        .where(ChapterCacheVersion.tenant_id == actor.tenant_id)
    ) or 0
    cache_hit_rate = 0.0 if total_lectures == 0 else (float(total_cached) / float(total_lectures)) * 100.0

    latency_rows = session.execute(
        select(
            AgentRun.started_at,
            AgentRun.finished_at,
            AgentRun.status
        ).where(
            AgentRun.tenant_id == actor.tenant_id,
            AgentRun.created_at >= last30_start,
            AgentRun.run_type.in_(['GENERATE_LECTURE', 'GENERATE_BATCH'])
        )
    ).all()

    latency_samples: list[float] = []
    total_runs = 0
    failed_runs = 0
    for started_at, finished_at, status in latency_rows:
        total_runs += 1
        if status == JobStatus.FAILED:
            failed_runs += 1
        if not started_at or not finished_at or finished_at < started_at:
            continue
        latency_samples.append((finished_at - started_at).total_seconds() * 1000.0)

    fail_rate = 0.0 if total_runs == 0 else (failed_runs / total_runs) * 100.0

    return {
        'last7dCost': round(float(last7_cost), 2),
        'last30dCost': round(float(last30_cost), 2),
        'projectedMonthly': round(float(projected_monthly), 2),
        'cacheHitRate': round(float(cache_hit_rate), 2),
        'p95LatencyMs': round(_p95(latency_samples), 2),
        'failRate': round(float(fail_rate), 2),
        'updatedAt': datetime.utcnow().isoformat()
    }


@app.get('/api/observability/llm-adaptive')
def observability_llm_adaptive(
    actor: RequestActor = Depends(require_permission('observability', 'read'))
) -> dict:
    _ = actor
    return get_llm_adaptive_snapshot(redis_client)


@app.get('/api/stream/system')
async def stream_system(
    request: Request,
    actor: RequestActor = Depends(require_permission('observability', 'read')),
    session: Session = Depends(session_dep)
) -> StreamingResponse:
    """Unified SSE stream for system-wide events."""

    async def system_event_generator():
        while True:
            if await request.is_disconnected():
                break

            # Gather current state
            recon_runs = session.scalars(
                select(AgentRun).where(
                    AgentRun.tenant_id == actor.tenant_id,
                    AgentRun.status.in_([JobStatus.QUEUED, JobStatus.RUNNING])
                ).order_by(desc(AgentRun.updated_at)).limit(100)
            ).all()
            _reconcile_stale_queued_runs(session, recon_runs)

            running_runs = session.scalars(
                select(AgentRun).where(
                    AgentRun.tenant_id == actor.tenant_id,
                    AgentRun.status == JobStatus.RUNNING
                ).limit(10)
            ).all()

            for run in running_runs:
                event = {
                    'type': 'task',
                    'payload': {
                        'id': str(run.id),
                        'type': run.run_type,
                        'status': run.status.value,
                        'message': run.message
                    },
                    'timestamp': datetime.utcnow().isoformat()
                }
                yield f'data: {json.dumps(event, ensure_ascii=False)}\n\n'

            # Heartbeat
            heartbeat = {
                'type': 'heartbeat',
                'payload': {},
                'timestamp': datetime.utcnow().isoformat()
            }
            yield f'data: {json.dumps(heartbeat)}\n\n'

            session.expire_all()
            await asyncio.sleep(2)

    return StreamingResponse(system_event_generator(), media_type='text/event-stream')


# ── Phase B: Production Endpoints ──

@app.get('/api/production/runs')
def production_runs(
    actor: RequestActor = Depends(require_permission('production', 'read')),
    session: Session = Depends(session_dep)
) -> dict:
    """List recent production runs."""
    runs = session.scalars(
        select(AgentRun).where(AgentRun.tenant_id == actor.tenant_id).order_by(desc(AgentRun.updated_at)).limit(50)
    ).all()
    _reconcile_stale_queued_runs(session, runs)

    lecture_ids = [run.lecture_id for run in runs if run.lecture_id is not None]
    lectures = {}
    sections = {}
    courses = {}
    if lecture_ids:
        lecture_rows = session.scalars(
            select(Lecture).where(
                Lecture.id.in_(lecture_ids),
                Lecture.tenant_id == actor.tenant_id
            )
        ).all()
        lectures = {lecture.id: lecture for lecture in lecture_rows}
        section_ids = {lecture.section_id for lecture in lecture_rows if lecture.section_id is not None}
        course_ids_from_lecture = {lecture.course_id for lecture in lecture_rows if lecture.course_id is not None}
        if section_ids:
            section_rows = session.scalars(
                select(Section).where(
                    Section.id.in_(section_ids),
                    Section.tenant_id == actor.tenant_id
                )
            ).all()
            sections = {section.id: section for section in section_rows}
        course_ids = set(course_ids_from_lecture) | {run.course_id for run in runs if run.course_id is not None}
        if course_ids:
            course_rows = session.scalars(
                select(Course).where(
                    Course.id.in_(course_ids),
                    Course.tenant_id == actor.tenant_id
                )
            ).all()
            courses = {course.id: course for course in course_rows}

    return {
        'runs': [
            {
                'id': str(r.id),
                'type': r.run_type,
                'status': r.status.value,
                'message': r.message,
                'stage': r.stage,
                'lectureId': str(r.lecture_id) if r.lecture_id else None,
                'courseId': str(r.course_id) if r.course_id else None,
                'lectureTitle': (
                    lectures[r.lecture_id].title_zh or lectures[r.lecture_id].title
                ) if r.lecture_id and r.lecture_id in lectures else None,
                'sectionId': str(lectures[r.lecture_id].section_id) if r.lecture_id and r.lecture_id in lectures else None,
                'sectionTitle': (
                    sections[lectures[r.lecture_id].section_id].title_zh
                    or sections[lectures[r.lecture_id].section_id].title
                ) if r.lecture_id and r.lecture_id in lectures and lectures[r.lecture_id].section_id in sections else None,
                'courseName': courses[r.course_id].name if r.course_id and r.course_id in courses else (
                    courses[lectures[r.lecture_id].course_id].name if r.lecture_id and r.lecture_id in lectures and lectures[r.lecture_id].course_id in courses else None
                ),
                'tokenIn': r.token_in,
                'tokenOut': r.token_out,
                'costUsd': r.cost_usd,
                'retryCount': r.retry_count,
                'createdAt': r.created_at.isoformat(),
                'startedAt': (r.started_at.isoformat() if r.started_at else None),
                'finishedAt': (r.finished_at.isoformat() if r.finished_at else None),
                'lastActionAt': (r.last_action_at.isoformat() if r.last_action_at else r.updated_at.isoformat()),
                'updatedAt': r.updated_at.isoformat()
            }
            for r in runs
        ]
    }


@app.get('/api/production/runs/{run_id}/dag')
def production_run_dag(
    run_id: UUID,
    actor: RequestActor = Depends(require_permission('production', 'read')),
    session: Session = Depends(session_dep)
) -> dict:
    """Get DAG node/edge state for a specific run."""
    run = session.scalar(
        select(AgentRun).where(
            AgentRun.id == run_id,
            AgentRun.tenant_id == actor.tenant_id
        )
    )
    if not run:
        raise HTTPException(status_code=404, detail='Run not found')
    _reconcile_stale_queued_runs(session, [run])

    # Return DAG structure with stage-aware status.
    dag_nodes = [
        {'id': 'chief_editor', 'label': '总编调度', 'status': _compute_dag_node_status(run, 'chief_editor')},
        {'id': 'knowledge_parser', 'label': '知识解析', 'status': _compute_dag_node_status(run, 'knowledge_parser')},
        {'id': 'context_keeper', 'label': '上下文记忆', 'status': _compute_dag_node_status(run, 'context_keeper')},
        {'id': 'struct_designer', 'label': '结构设计', 'status': _compute_dag_node_status(run, 'struct_designer')},
        {'id': 'content_writer', 'label': '内容创作', 'status': _compute_dag_node_status(run, 'content_writer')},
        {'id': 'pre_quality', 'label': '预质检', 'status': _compute_dag_node_status(run, 'pre_quality')},
        {'id': 'language_polisher', 'label': '语言精修', 'status': _compute_dag_node_status(run, 'language_polisher')},
        {'id': 'style_controller', 'label': '文风统一', 'status': _compute_dag_node_status(run, 'style_controller')},
        {'id': 'quality_inspector', 'label': '质量终审', 'status': _compute_dag_node_status(run, 'quality_inspector')},
        {'id': 'formatter', 'label': '格式化输出', 'status': _compute_dag_node_status(run, 'formatter')}
    ]
    dag_edges = [
        {'source': 'chief_editor', 'target': 'knowledge_parser'},
        {'source': 'chief_editor', 'target': 'context_keeper'},
        {'source': 'knowledge_parser', 'target': 'struct_designer'},
        {'source': 'context_keeper', 'target': 'struct_designer'},
        {'source': 'struct_designer', 'target': 'content_writer'},
        {'source': 'content_writer', 'target': 'pre_quality'},
        {'source': 'pre_quality', 'target': 'language_polisher'},
        {'source': 'pre_quality', 'target': 'style_controller'},
        {'source': 'language_polisher', 'target': 'quality_inspector'},
        {'source': 'style_controller', 'target': 'quality_inspector'},
        {'source': 'quality_inspector', 'target': 'formatter'}
    ]

    return {'nodes': dag_nodes, 'edges': dag_edges, 'stage': run.stage, 'status': run.status.value}


@app.get('/api/production/runs/{run_id}/logs')
def production_run_logs(
    run_id: UUID,
    actor: RequestActor = Depends(require_permission('production', 'read')),
    session: Session = Depends(session_dep)
) -> dict:
    """Get logs for a specific run."""
    run = session.scalar(
        select(AgentRun).where(
            AgentRun.id == run_id,
            AgentRun.tenant_id == actor.tenant_id
        )
    )
    if not run:
        raise HTTPException(status_code=404, detail='Run not found')
    _reconcile_stale_queued_runs(session, [run])

    stage_node_id = _normalize_stage_node_id(run.stage) or _fallback_node_id_for_status(run.status)
    lecture = session.scalar(
        select(Lecture).where(
            Lecture.id == run.lecture_id,
            Lecture.tenant_id == actor.tenant_id
        )
    ) if run.lecture_id else None
    section = session.scalar(
        select(Section).where(
            Section.id == lecture.section_id,
            Section.tenant_id == actor.tenant_id
        )
    ) if lecture else None
    course = session.scalar(
        select(Course).where(
            Course.id == run.course_id,
            Course.tenant_id == actor.tenant_id
        )
    ) if run.course_id else (
        session.scalar(
            select(Course).where(
                Course.id == lecture.course_id,
                Course.tenant_id == actor.tenant_id
            )
        ) if lecture else None
    )

    events = session.scalars(
        select(AgentRunEvent).where(
            AgentRunEvent.run_id == run.id,
            AgentRunEvent.tenant_id == actor.tenant_id
        ).order_by(AgentRunEvent.created_at.asc())
    ).all()

    logs_payload: list[dict] = []
    for idx, event in enumerate(events):
        payload = event.payload if isinstance(event.payload, dict) else {}
        duration_value = payload.get('durationSec') if isinstance(payload, dict) else None
        duration_sec: float | None = None
        if isinstance(duration_value, (int, float)):
            duration_sec = float(duration_value)
        elif events:
            next_ts = (
                events[idx + 1].created_at
                if idx + 1 < len(events)
                else (run.finished_at or run.updated_at or event.created_at)
            )
            duration_sec = max((next_ts - event.created_at).total_seconds(), 0.0)

        logs_payload.append(
            {
                'timestamp': event.created_at.isoformat(),
                'nodeId': event.node_id,
                'level': event.level,
                'message': event.message,
                'durationSec': (round(duration_sec, 3) if duration_sec is not None else None)
            }
        )

    if not logs_payload:
        logs_payload = [
            {
                'timestamp': run.created_at.isoformat(),
                'nodeId': 'scheduler',
                'level': 'info',
                'message': f'任务已创建: {run.run_type}',
                'durationSec': None
            },
            {
                'timestamp': run.updated_at.isoformat(),
                'nodeId': stage_node_id,
                'level': 'info' if run.status != JobStatus.FAILED else 'error',
                'message': run.message or f'状态: {run.status.value}',
                'durationSec': None
            }
        ]

    return {
        'context': {
            'courseId': str(course.id) if course else None,
            'courseName': course.name if course else None,
            'sectionId': str(section.id) if section else None,
            'sectionTitle': (section.title_zh or section.title) if section else None,
            'lectureId': str(lecture.id) if lecture else (str(run.lecture_id) if run.lecture_id else None),
            'lectureTitle': (lecture.title_zh or lecture.title) if lecture else None
        },
        'logs': logs_payload
    }


@app.post('/api/production/runs/{run_id}/pause')
def production_run_pause(
    run_id: UUID,
    actor: RequestActor = Depends(require_permission('production', 'write')),
    session: Session = Depends(session_dep)
) -> dict:
    run = session.scalar(
        select(AgentRun).where(
            AgentRun.id == run_id,
            AgentRun.tenant_id == actor.tenant_id
        )
    )
    if not run:
        raise HTTPException(status_code=404, detail='Run not found')
    if run.status != JobStatus.QUEUED:
        raise HTTPException(status_code=409, detail='Only queued runs can be paused')
    if _normalize_stage_node_id(run.stage) == 'queue_paused':
        return {'ok': True, 'status': run.status.value, 'stage': run.stage}

    remove_queued_job(str(run.id))
    run.stage = 'QUEUE_PAUSED'
    run.message = '任务已暂停'
    run.last_action_at = datetime.utcnow()
    append_run_event(session, run, node_id='queue_paused', message='任务已暂停', level='warning')
    session.flush()
    return {'ok': True, 'status': run.status.value, 'stage': run.stage}


@app.post('/api/production/runs/{run_id}/resume')
def production_run_resume(
    run_id: UUID,
    actor: RequestActor = Depends(require_permission('production', 'write')),
    session: Session = Depends(session_dep)
) -> dict:
    run = session.scalar(
        select(AgentRun).where(
            AgentRun.id == run_id,
            AgentRun.tenant_id == actor.tenant_id
        )
    )
    if not run:
        raise HTTPException(status_code=404, detail='Run not found')
    if run.status != JobStatus.QUEUED:
        raise HTTPException(status_code=409, detail='Only queued runs can be resumed')
    if _normalize_stage_node_id(run.stage) != 'queue_paused':
        raise HTTPException(status_code=409, detail='Run is not paused')

    if run.run_type == 'GENERATE_LECTURE':
        force = bool((run.result_snapshot or {}).get('force', False))
        priority = str((run.result_snapshot or {}).get('priority', 'high'))
        enqueue_generation(str(run.id), force=force, priority=priority)
    elif run.run_type == 'GENERATE_BATCH':
        enqueue_batch(str(run.id))
    else:
        raise HTTPException(status_code=409, detail='Unsupported run type for resume')

    run.stage = 'QUEUE_PENDING'
    run.message = '任务已恢复，等待 Worker 执行'
    run.last_action_at = datetime.utcnow()
    append_run_event(session, run, node_id='queue_pending', message='任务已恢复，等待 Worker 执行')
    session.flush()
    return {'ok': True, 'status': run.status.value, 'stage': run.stage}


@app.post('/api/production/runs/{run_id}/cancel')
def production_run_cancel(
    run_id: UUID,
    actor: RequestActor = Depends(require_permission('production', 'write')),
    session: Session = Depends(session_dep)
) -> dict:
    run = session.scalar(
        select(AgentRun).where(
            AgentRun.id == run_id,
            AgentRun.tenant_id == actor.tenant_id
        )
    )
    if not run:
        raise HTTPException(status_code=404, detail='Run not found')
    if run.status != JobStatus.QUEUED:
        raise HTTPException(status_code=409, detail='Only queued runs can be canceled')

    remove_queued_job(str(run.id))
    run.status = JobStatus.CANCELED
    run.stage = 'QUEUE_CANCELED'
    run.message = '任务已取消'
    run.finished_at = datetime.utcnow()
    run.last_action_at = datetime.utcnow()
    append_run_event(session, run, node_id='queue_canceled', message='任务已取消', level='warning')
    session.flush()
    return {'ok': True, 'status': run.status.value, 'stage': run.stage}


@app.post('/api/production/runs/{run_id}/remove')
def production_run_remove(
    run_id: UUID,
    actor: RequestActor = Depends(require_permission('production', 'delete')),
    session: Session = Depends(session_dep)
) -> dict:
    run = session.scalar(
        select(AgentRun).where(
            AgentRun.id == run_id,
            AgentRun.tenant_id == actor.tenant_id
        )
    )
    if not run:
        raise HTTPException(status_code=404, detail='Run not found')
    if run.status == JobStatus.RUNNING:
        raise HTTPException(status_code=409, detail='Running run cannot be removed')

    remove_queued_job(str(run.id))
    session.delete(run)
    session.flush()
    return {'ok': True}


@app.get('/api/production/workflows/default')
def get_default_workflow(
    actor: RequestActor = Depends(require_permission('production', 'read')),
    session: Session = Depends(session_dep)
) -> dict:
    """Get the default workflow configuration."""
    from app.models import WorkflowConfig
    wf = session.scalar(
        select(WorkflowConfig).where(
            WorkflowConfig.tenant_id == actor.tenant_id,
            WorkflowConfig.is_default == True
        )
    )  # noqa: E712
    if wf:
        return {
            'id': str(wf.id),
            'name': wf.name,
            'dagJson': wf.dag_json,
            'isDefault': wf.is_default,
            'createdAt': wf.created_at.isoformat(),
            'updatedAt': wf.updated_at.isoformat()
        }
    # Return a default configuration
    return {
        'id': 'default',
        'name': 'default',
        'dagJson': {'nodes': [], 'edges': []},
        'isDefault': True,
        'createdAt': datetime.utcnow().isoformat(),
        'updatedAt': datetime.utcnow().isoformat()
    }


@app.put('/api/production/workflows/default')
def save_default_workflow(
    payload: dict,
    actor: RequestActor = Depends(require_permission('production', 'write')),
    session: Session = Depends(session_dep)
) -> dict:
    """Save/update the default workflow configuration."""
    from app.models import WorkflowConfig
    wf = session.scalar(
        select(WorkflowConfig).where(
            WorkflowConfig.tenant_id == actor.tenant_id,
            WorkflowConfig.is_default == True
        )
    )  # noqa: E712
    if wf:
        wf.dag_json = payload.get('dagJson', {})
        wf.name = payload.get('name', wf.name)
        wf.updated_at = datetime.utcnow()
    else:
        wf = WorkflowConfig(
            tenant_id=actor.tenant_id,
            name=payload.get('name', 'default'),
            dag_json=payload.get('dagJson', {}),
            is_default=True
        )
        session.add(wf)
    session.flush()
    return {'status': 'saved', 'id': str(wf.id)}


# ── Phase C: Reader Collaboration Endpoints ──

@app.post('/api/lectures/{lecture_id}/assist')
def assist_lecture(
    lecture_id: UUID,
    payload: dict,
    actor: RequestActor = Depends(require_permission('library', 'write')),
    session: Session = Depends(session_dep)
) -> dict:
    """AI-assist action on selected text."""
    lecture = session.scalar(
        select(Lecture).where(
            Lecture.id == lecture_id,
            Lecture.tenant_id == actor.tenant_id
        )
    )
    if not lecture:
        raise HTTPException(status_code=404, detail='Lecture not found')

    action = str(payload.get('action', 'rewrite'))
    selected_text = str(payload.get('selectedText', '')).strip()
    context_text = str(payload.get('context', '')).strip()

    if not selected_text:
        raise HTTPException(status_code=400, detail='selectedText is required')

    action_prompts = {
        'rewrite': '请在不改变原意的前提下重写以下内容，提升中文表达质量。',
        'expand': '请扩展以下内容，补充必要上下文与关键细节，但不要偏题。',
        'explain': '请解释以下内容的技术含义与上下文，给出通俗但专业的说明。',
        'summarize': '请将以下内容总结为精炼段落，保留关键信息。',
        'improve_clarity': '请优化以下内容的清晰度与逻辑连接，使其更易读。',
        'add_example': '请基于以下内容补充一个贴近实战的示例。'
    }
    task_prompt = action_prompts.get(action, action_prompts['rewrite'])
    base_context = lecture.generated_content or lecture.raw_source_excerpt or ''
    if context_text:
        base_context = context_text

    system_prompt = (
        '你是中文技术书编辑助手。'
        '输出必须是可直接替换原文的纯Markdown片段；'
        '不要添加解释性前缀，不要输出多余标题。'
    )
    user_prompt = (
        f'任务：{task_prompt}\n\n'
        f'章节上下文（可选）：\n{base_context[:1200]}\n\n'
        f'待处理文本：\n{selected_text}'
    )
    result = complete_cached(
        session=session,
        redis_client=redis_client,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        model=settings.llm_model_for_role('reviewer'),
        role='reviewer',
        temperature=settings.llm_temperature_for_role('reviewer')
    )

    return {
        'action': action,
        'result': result.content.strip(),
        'lectureId': str(lecture_id),
        'tokenIn': result.token_in,
        'tokenOut': result.token_out,
        'costUsd': result.cost_usd
    }


@app.get('/api/lectures/{lecture_id}/versions')
def lecture_versions(
    lecture_id: UUID,
    actor: RequestActor = Depends(require_permission('library', 'read')),
    session: Session = Depends(session_dep)
) -> dict:
    """List all versions of a lecture."""
    from app.models import LectureVersion as LV
    versions = session.scalars(
        select(LV).where(
            LV.lecture_id == lecture_id,
            LV.tenant_id == actor.tenant_id
        ).order_by(desc(LV.version_no))
    ).all()

    if not versions:
        # Fall back to cache versions
        cache_versions = session.scalars(
            select(ChapterCacheVersion)
            .where(ChapterCacheVersion.lecture_id == lecture_id)
            .where(ChapterCacheVersion.tenant_id == actor.tenant_id)
            .order_by(desc(ChapterCacheVersion.version_no))
        ).all()
        return {
            'versions': [
                {
                    'id': str(v.id),
                    'lectureId': str(v.lecture_id),
                    'versionNo': v.version_no,
                    'createdAt': v.created_at.isoformat()
                }
                for v in cache_versions
            ]
        }

    return {
        'versions': [
            {
                'id': str(v.id),
                'lectureId': str(v.lecture_id),
                'versionNo': v.version_no,
                'createdAt': v.created_at.isoformat()
            }
            for v in versions
        ]
    }


@app.get('/api/lectures/{lecture_id}/diff')
def lecture_diff(
    lecture_id: UUID,
    actor: RequestActor = Depends(require_permission('library', 'read')),
    session: Session = Depends(session_dep)
) -> dict:
    """Compare two versions of a lecture."""
    # Simplified: compare latest two cache versions
    versions = session.scalars(
        select(ChapterCacheVersion)
        .where(
            ChapterCacheVersion.lecture_id == lecture_id,
            ChapterCacheVersion.tenant_id == actor.tenant_id
        )
        .order_by(desc(ChapterCacheVersion.version_no))
        .limit(2)
    ).all()

    if len(versions) < 2:
        return {'chunks': [], 'message': '版本不足，无法生成差异'}

    return {
        'oldVersion': versions[1].version_no,
        'newVersion': versions[0].version_no,
        'oldContent': versions[1].markdown_content[:500],
        'newContent': versions[0].markdown_content[:500],
        'chunks': [
            {'type': 'unchanged', 'content': '（差异对比摘要）'}
        ]
    }
