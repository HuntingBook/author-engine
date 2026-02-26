from __future__ import annotations

from redis import Redis
from rq.exceptions import NoSuchJobError
from rq.job import Job
from rq import Queue

from app.config import settings

redis_client = Redis.from_url(settings.redis_url)

generation_high_queue = Queue('generation_high', connection=redis_client, default_timeout=1200)
generation_queue = Queue('generation', connection=redis_client, default_timeout=1200)  # legacy compatibility
generation_low_queue = Queue('generation_low', connection=redis_client, default_timeout=1200)
export_queue = Queue('export', connection=redis_client, default_timeout=900)

_ACTIVE_JOB_STATUSES = {'queued', 'started', 'deferred', 'scheduled'}


def enqueue_generation(run_id: str, force: bool = False, priority: str = 'high') -> None:
    from app import jobs as jobs_module

    level = (priority or 'high').strip().lower()
    if level == 'low':
        queue = generation_low_queue
    elif level == 'normal':
        queue = generation_queue
    else:
        queue = generation_high_queue
    queue.enqueue(jobs_module.process_generation_run, run_id, force, job_id=run_id)


def enqueue_batch(run_id: str) -> None:
    from app import jobs as jobs_module

    generation_queue.enqueue(jobs_module.process_batch_run, run_id, job_id=run_id)


def enqueue_export(export_job_id: str) -> None:
    from app import jobs as jobs_module

    export_queue.enqueue(jobs_module.process_export_run, export_job_id, job_id=export_job_id)


def remove_queued_job(job_id: str) -> bool:
    try:
        job = Job.fetch(job_id, connection=redis_client)
    except NoSuchJobError:
        return False
    job.delete(remove_from_queue=True)
    return True


def is_active_job(job_id: str) -> bool:
    try:
        job = Job.fetch(job_id, connection=redis_client)
    except NoSuchJobError:
        return False
    status = (job.get_status(refresh=True) or '').strip().lower()
    return status in _ACTIVE_JOB_STATUSES
