from __future__ import annotations

from datetime import datetime
import re
import time

from redis import Redis
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.cache import build_source_hash, invalidate_lecture_cache
from app.config import settings
from app.content_postprocess import strip_book_navigation
from app.dag import build_graph
from app.models import AgentRun, ChapterCacheVersion, JobStatus, Lecture, Section
from app.prompts import PROMPT_VERSION
from app.run_events import append_run_event
from app.sanitizer import sanitize_source_text


def _node_to_stage(node_name: str) -> str:
    s1 = re.sub(r'(.)([A-Z][a-z]+)', r'\1_\2', node_name)
    s2 = re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', s1)
    return s2.upper()


_GENERATION_LOCK_TTL_SECONDS = 20 * 60
_FOLLOWER_WAIT_SECONDS = 60


def _generation_lock_key(lecture_id: str) -> str:
    return f'generation:singleflight:{lecture_id}'


def _acquire_generation_lock(redis_client: Redis, lecture_id: str, owner: str) -> bool:
    return bool(redis_client.set(_generation_lock_key(lecture_id), owner, nx=True, ex=_GENERATION_LOCK_TTL_SECONDS))


def _release_generation_lock(redis_client: Redis, lecture_id: str, owner: str) -> None:
    key = _generation_lock_key(lecture_id)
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


def _latest_version_for_hash(session: Session, lecture_uuid, source_hash: str) -> tuple[ChapterCacheVersion | None, str]:
    latest_version = session.scalar(
        select(ChapterCacheVersion)
        .where(ChapterCacheVersion.lecture_id == lecture_uuid)
        .order_by(desc(ChapterCacheVersion.version_no))
    )
    if latest_version is None or latest_version.source_hash != source_hash:
        return None, ''
    normalized_markdown = strip_book_navigation(latest_version.markdown_content or '')
    return latest_version, normalized_markdown


def _to_plain_fragment(value: str | None, *, keep_tail: bool = False, max_chars: int = 220) -> str:
    raw = value or ''
    if not raw:
        return ''
    text = re.sub(r'```[\s\S]*?```', ' ', raw)
    text = re.sub(r'`([^`]+)`', r'\1', text)
    text = re.sub(r'^#{1,6}\s*', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*[-*+]\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'\s+', ' ', text).strip()
    if not text:
        return ''
    if len(text) <= max_chars:
        return text
    return text[-max_chars:].lstrip('，。；： ') if keep_tail else text[:max_chars].rstrip('，。；： ')


def _neighbor_lectures(session: Session, lecture: Lecture) -> tuple[Lecture | None, Lecture | None]:
    ordered = session.scalars(
        select(Lecture)
        .join(Section, Section.id == Lecture.section_id)
        .where(Lecture.course_id == lecture.course_id)
        .order_by(Section.order_no.asc(), Lecture.order_no.asc(), Lecture.created_at.asc())
    ).all()
    if not ordered:
        return None, None
    current_index = next((idx for idx, item in enumerate(ordered) if item.id == lecture.id), -1)
    if current_index < 0:
        return None, None
    prev_item = ordered[current_index - 1] if current_index > 0 else None
    next_item = ordered[current_index + 1] if current_index < len(ordered) - 1 else None
    return prev_item, next_item


def run_generation_for_lecture(
    session: Session,
    redis_client: Redis,
    lecture_id: str,
    run_id: str,
    force: bool = False
) -> JobStatus:
    lecture = session.scalar(select(Lecture).where(Lecture.id == lecture_id))
    run = session.scalar(select(AgentRun).where(AgentRun.id == run_id))
    if lecture is None or run is None:
        return JobStatus.FAILED
    if lecture.prompt_version != PROMPT_VERSION:
        lecture.prompt_version = PROMPT_VERSION

    source_text = sanitize_source_text(lecture.raw_source_excerpt or '')
    current_model_profile = settings.active_model_profile()
    source_hash = build_source_hash(source_text, lecture.prompt_version, current_model_profile)

    latest_version, latest_markdown = _latest_version_for_hash(session, lecture.id, source_hash)

    has_usable_cached_content = bool(latest_markdown.strip())

    if (
        not force
        and latest_version
        and latest_version.source_hash == source_hash
        and has_usable_cached_content
    ):
        normalized_markdown = latest_markdown
        if normalized_markdown != latest_version.markdown_content:
            latest_version.markdown_content = normalized_markdown
        lecture.generated_content = normalized_markdown
        lecture.quality_score = latest_version.quality_score
        lecture.model_profile = current_model_profile
        lecture.status = latest_version.status.value
        run.status = JobStatus.PASSED
        run.stage = 'CACHE_HIT'
        run.message = '缓存命中：源哈希未变化'
        run.token_in = latest_version.token_in
        run.token_out = latest_version.token_out
        run.cost_usd = latest_version.cost_usd
        run.last_action_at = datetime.utcnow()
        append_run_event(
            session,
            run,
            node_id='cache_hit',
            message='缓存命中：源哈希未变化',
            payload={'sourceHash': source_hash}
        )
        return JobStatus.PASSED

    if (
        not force
        and latest_version
        and latest_version.source_hash == source_hash
        and not has_usable_cached_content
    ):
        run.stage = 'CACHE_MISS'
        run.message = '缓存记录存在但正文为空，已转为重新生成'
        run.last_action_at = datetime.utcnow()
        append_run_event(session, run, node_id='cache_miss', message=run.message, level='warning')

    lock_owner = str(run.id)
    lock_acquired = _acquire_generation_lock(redis_client, str(lecture.id), lock_owner)
    if not lock_acquired:
        deadline = time.monotonic() + _FOLLOWER_WAIT_SECONDS
        while time.monotonic() < deadline:
            session.expire_all()
            waited_version, waited_markdown = _latest_version_for_hash(session, lecture.id, source_hash)
            if waited_version and waited_markdown.strip():
                lecture.generated_content = waited_markdown
                lecture.quality_score = waited_version.quality_score
                lecture.model_profile = current_model_profile
                lecture.status = waited_version.status.value
                run.status = JobStatus.PASSED
                run.stage = 'CACHE_HIT'
                run.message = '并发去重：复用同小节进行中任务结果'
                run.token_in = waited_version.token_in
                run.token_out = waited_version.token_out
                run.cost_usd = waited_version.cost_usd
                run.last_action_at = datetime.utcnow()
                append_run_event(
                    session,
                    run,
                    node_id='cache_hit',
                    message='并发去重：复用同小节进行中任务结果'
                )
                return JobStatus.PASSED
            time.sleep(1)
        run.status = JobStatus.CANCELED
        run.stage = 'QUEUE_CANCELED'
        run.message = '并发去重：已有同小节任务进行中，请稍后刷新查看结果'
        run.last_action_at = datetime.utcnow()
        append_run_event(session, run, node_id='queue_canceled', message=run.message, level='warning')
        return JobStatus.CANCELED

    section = session.scalar(select(Section).where(Section.id == lecture.section_id))
    chapter_title = section.title if section else '第1章：课程章节'
    previous_lecture, next_lecture = _neighbor_lectures(session, lecture)
    previous_lecture_title = (
        previous_lecture.title_zh
        or previous_lecture.title
    ) if previous_lecture else ''
    next_lecture_title = (
        next_lecture.title_zh
        or next_lecture.title
    ) if next_lecture else ''
    previous_lecture_tail = _to_plain_fragment(
        previous_lecture.generated_content if previous_lecture else '',
        keep_tail=True,
        max_chars=220
    )
    next_lecture_focus = _to_plain_fragment(
        next_lecture.raw_source_excerpt if next_lecture else '',
        keep_tail=False,
        max_chars=180
    )

    try:
        app = build_graph(redis_client, bypass_prompt_cache=force)
        state = {
            'course_id': str(lecture.course_id),
            'chapter_title': chapter_title,
            'lecture_title': lecture.title,
            'english_title': lecture.english_title or 'English Title',
            'source_excerpt': source_text,
            'previous_lecture_title': previous_lecture_title,
            'previous_lecture_tail': previous_lecture_tail,
            'next_lecture_title': next_lecture_title,
            'next_lecture_focus': next_lecture_focus,
            'trace_id': str(run.id),
            'retry_count': run.retry_count,
            'token_in': 0,
            'token_out': 0,
            'cost_usd': 0.0
        }

        run.status = JobStatus.RUNNING
        run.stage = 'DAG_RUNNING'
        run.message = '阶段A并行执行中'
        run.last_action_at = datetime.utcnow()
        append_run_event(session, run, node_id='dag_running', message=run.message)
        session.commit()

        result: dict = dict(state)
        step_started_at = datetime.utcnow()
        for event in app.stream(state, stream_mode='updates'):
            if not isinstance(event, dict):
                continue
            for node_name, patch in event.items():
                now = datetime.utcnow()
                elapsed_sec = max((now - step_started_at).total_seconds(), 0.0)
                node_duration_sec = elapsed_sec
                if isinstance(patch, dict):
                    raw_duration = patch.get('__duration_sec')
                    if isinstance(raw_duration, (int, float)):
                        node_duration_sec = max(float(raw_duration), 0.0)
                run.stage = _node_to_stage(node_name)
                run.message = f'{run.stage} 执行完成'
                run.last_action_at = datetime.utcnow()
                append_run_event(
                    session,
                    run,
                    node_id=run.stage.lower(),
                    message=run.message,
                    payload={'durationSec': round(node_duration_sec, 3)}
                )
                if isinstance(patch, dict):
                    for key, value in patch.items():
                        if isinstance(key, str) and key.startswith('__'):
                            continue
                        result[key] = value
                step_started_at = now
            session.commit()
    finally:
        _release_generation_lock(redis_client, str(lecture.id), lock_owner)

    passed = bool(result.get('passed', False))
    status = JobStatus.PASSED if passed else JobStatus.NEEDS_REVIEW
    if not passed and run.retry_count < settings.max_retries:
        run.retry_count += 1
        run.message = '质检未通过，执行定向重试'

    max_version = session.scalar(
        select(func.max(ChapterCacheVersion.version_no)).where(ChapterCacheVersion.lecture_id == lecture.id)
    )
    next_version = (max_version or 0) + 1

    markdown = strip_book_navigation(result.get('final_markdown', ''))
    quality_score = float(result.get('quality_score', 0))

    cache_version = ChapterCacheVersion(
        tenant_id=lecture.tenant_id,
        lecture_id=lecture.id,
        version_no=next_version,
        markdown_content=markdown,
        quality_score=quality_score,
        status=status,
        source_hash=source_hash,
        prompt_version=lecture.prompt_version,
        model_profile=current_model_profile,
        token_in=int(result.get('token_in', 0)),
        token_out=int(result.get('token_out', 0)),
        cost_usd=float(result.get('cost_usd', 0.0))
    )
    session.add(cache_version)

    lecture.generated_content = markdown
    lecture.quality_score = quality_score
    lecture.source_hash = source_hash
    lecture.model_profile = current_model_profile
    lecture.status = status.value
    lecture.updated_at = datetime.utcnow()

    run.status = status
    run.stage = 'QUALITY_GATE'
    run.token_in = int(result.get('token_in', 0))
    run.token_out = int(result.get('token_out', 0))
    run.cost_usd = float(result.get('cost_usd', 0.0))
    issues = [str(issue) for issue in (result.get('quality_issues') or [])]
    if status == JobStatus.PASSED:
        run.message = '生成完成' if not issues else f'生成完成（提示：{"; ".join(issues)}）'
    else:
        run.message = '; '.join(issues) if issues else '质检未通过'
    run.last_action_at = datetime.utcnow()
    run.result_snapshot = {
        'quality_score': quality_score,
        'issues': result.get('quality_issues', []),
        'trace_id': result.get('trace_id')
    }
    append_run_event(
        session,
        run,
        node_id='quality_gate',
        level='info' if status == JobStatus.PASSED else 'warning',
        message=run.message or ('生成完成' if status == JobStatus.PASSED else '质检未通过'),
        payload={'qualityScore': quality_score, 'issues': result.get('quality_issues', [])}
    )

    # DB is source of truth: invalidate lecture cache after successful write,
    # then let read path repopulate Redis from latest DB version.
    invalidate_lecture_cache(
        redis_client,
        str(lecture.course_id),
        str(lecture.section_id),
        str(lecture.id)
    )

    return status
