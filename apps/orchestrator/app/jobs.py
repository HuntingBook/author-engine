from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from app.config import settings
from app.db import get_session
from app.models import AgentRun, ExportJob, JobStatus, Lecture
from app.queue import enqueue_generation, redis_client
from app.run_events import append_run_event
from app.services.exporter import run_export_job
from app.services.generation import run_generation_for_lecture


def _publish(job_id: str, payload: str) -> None:
    redis_client.publish(f'job:{job_id}', payload)


def process_generation_run(run_id: str, force: bool = False) -> None:
    with get_session() as session:
        run = session.scalar(select(AgentRun).where(AgentRun.id == run_id))
        if run is None or run.lecture_id is None:
            return

        try:
            run.status = JobStatus.RUNNING
            run.stage = 'DAG_RUNNING'
            run.message = '任务执行中'
            if run.started_at is None:
                run.started_at = datetime.utcnow()
            run.last_action_at = datetime.utcnow()
            append_run_event(session, run, node_id='queue_dispatcher', message='Worker 已接单，开始执行任务')
            session.commit()
            _publish(str(run.id), 'RUNNING')
            status = run_generation_for_lecture(session, redis_client, str(run.lecture_id), str(run.id), force=force)
            retries = 0
            while status == JobStatus.NEEDS_REVIEW and retries < settings.max_retries:
                retries += 1
                append_run_event(session, run, node_id='quality_gate', level='warning', message=f'质检未通过，触发第 {retries} 次重试')
                session.commit()
                _publish(str(run.id), f'RETRY_{retries}')
                status = run_generation_for_lecture(session, redis_client, str(run.lecture_id), str(run.id), force=True)

            if status in {JobStatus.PASSED, JobStatus.FAILED, JobStatus.NEEDS_REVIEW, JobStatus.CANCELED}:
                run.finished_at = datetime.utcnow()
            run.last_action_at = datetime.utcnow()
            append_run_event(
                session,
                run,
                node_id=(run.stage or 'scheduler').lower(),
                level='error' if status == JobStatus.FAILED else 'info',
                message=run.message or f'状态: {status.value}'
            )
            session.commit()
            _publish(str(run.id), status.value)
        except Exception as exc:
            # If generation raised during flush, this session is dirty and must rollback first.
            session.rollback()
            failed_run = session.scalar(select(AgentRun).where(AgentRun.id == run_id))
            if failed_run is None:
                return
            failed_run.status = JobStatus.FAILED
            failed_run.stage = 'WORKER_ERROR'
            failed_run.message = f'工作器执行失败: {str(exc)[:240]}'
            if failed_run.started_at is None:
                failed_run.started_at = datetime.utcnow()
            failed_run.finished_at = datetime.utcnow()
            failed_run.last_action_at = datetime.utcnow()
            append_run_event(session, failed_run, node_id='worker_error', level='error', message=failed_run.message)
            session.commit()
            _publish(str(failed_run.id), JobStatus.FAILED.value)


def process_batch_run(run_id: str) -> None:
    with get_session() as session:
        run = session.scalar(select(AgentRun).where(AgentRun.id == run_id))
        if run is None or run.course_id is None:
            return

        try:
            run.status = JobStatus.RUNNING
            run.stage = 'BATCH_DISPATCH'
            run.message = '批量任务执行中'
            if run.started_at is None:
                run.started_at = datetime.utcnow()
            run.last_action_at = datetime.utcnow()
            append_run_event(session, run, node_id='batch_dispatch', message='Worker 已接单，开始分发批量任务')
            session.commit()
            _publish(str(run.id), 'RUNNING')

            lectures = session.scalars(select(Lecture).where(Lecture.course_id == run.course_id)).all()
            dispatched = 0
            skipped = 0
            for lecture in lectures:
                active_subtask = session.scalar(
                    select(AgentRun)
                    .where(
                        AgentRun.lecture_id == lecture.id,
                        AgentRun.status.in_([JobStatus.QUEUED, JobStatus.RUNNING])
                    )
                    .order_by(AgentRun.created_at.desc())
                )
                if active_subtask is not None:
                    skipped += 1
                    continue
                nested_run = AgentRun(
                    tenant_id=run.tenant_id,
                    run_type='GENERATE_LECTURE',
                    lecture_id=lecture.id,
                    course_id=run.course_id,
                    stage='QUEUE_PENDING',
                    status=JobStatus.QUEUED,
                    message='批量任务子作业已入队，等待 Worker 执行',
                    result_snapshot={'force': False, 'priority': 'low'},
                    last_action_at=datetime.utcnow()
                )
                session.add(nested_run)
                session.flush()
                append_run_event(
                    session,
                    nested_run,
                    node_id='scheduler',
                    message=f'任务已创建: {nested_run.run_type}'
                )
                append_run_event(
                    session,
                    nested_run,
                    node_id='queue_pending',
                    message='批量任务子作业已入队，等待 Worker 执行'
                )
                enqueue_generation(str(nested_run.id), force=False, priority='low')
                dispatched += 1

            run.status = JobStatus.PASSED
            run.stage = 'BATCH_DISPATCHED'
            run.message = f'批量任务已分发：{dispatched} 个子任务入队，{skipped} 个跳过（已有进行中任务）'
            run.finished_at = datetime.utcnow()
            run.last_action_at = datetime.utcnow()
            append_run_event(
                session,
                run,
                node_id='batch_dispatched',
                level='info',
                message=run.message,
                payload={'dispatched': dispatched, 'skipped': skipped}
            )
            session.commit()
            _publish(str(run.id), run.status.value)
        except Exception as exc:
            run.status = JobStatus.FAILED
            run.stage = 'WORKER_ERROR'
            run.message = f'批量任务执行失败: {str(exc)[:240]}'
            if run.started_at is None:
                run.started_at = datetime.utcnow()
            run.finished_at = datetime.utcnow()
            run.last_action_at = datetime.utcnow()
            append_run_event(session, run, node_id='worker_error', level='error', message=run.message)
            session.commit()
            _publish(str(run.id), JobStatus.FAILED.value)


def process_export_run(export_job_id: str) -> None:
    with get_session() as session:
        export_job = session.scalar(select(ExportJob).where(ExportJob.id == export_job_id))
        if export_job is None:
            return

        _publish(str(export_job.id), 'RUNNING')
        status = run_export_job(session, str(export_job.id))
        _publish(str(export_job.id), status.value)
