from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta

from redis import Redis
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import SegmentCache


def build_source_hash(raw_source: str, prompt_version: str, model_profile: str) -> str:
    payload = f'{raw_source}\n::{prompt_version}\n::{model_profile}'
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def lecture_cache_key(
    course_id: str,
    section_id: str,
    lecture_id: str,
    source_hash: str,
    prompt_version: str,
    model_profile: str,
    style_profile: str = 'cn-publishing-v8'
) -> str:
    return (
        f'lecture:{course_id}:{section_id}:{lecture_id}:'
        f'{source_hash}:{prompt_version}:{model_profile}:{style_profile}'
    )


def lecture_cache_prefix(course_id: str, section_id: str, lecture_id: str) -> str:
    return f'lecture:{course_id}:{section_id}:{lecture_id}:'


def get_lecture_cache(redis_client: Redis, key: str) -> dict | None:
    payload = redis_client.get(key)
    if payload is None:
        return None
    return json.loads(payload)


def set_lecture_cache(redis_client: Redis, key: str, payload: dict) -> None:
    redis_client.setex(key, settings.cache_ttl_seconds, json.dumps(payload, ensure_ascii=False))


def invalidate_lecture_cache(redis_client: Redis, course_id: str, section_id: str, lecture_id: str) -> int:
    pattern = f'{lecture_cache_prefix(course_id, section_id, lecture_id)}*'
    deleted = 0
    keys: list = []
    for key in redis_client.scan_iter(match=pattern, count=200):
        keys.append(key)
        if len(keys) >= 200:
            deleted += redis_client.delete(*keys)
            keys.clear()
    if keys:
        deleted += redis_client.delete(*keys)
    return int(deleted)


def get_segment_cache(session: Session, cache_key: str) -> dict | None:
    row = session.scalar(
        select(SegmentCache).where(
            SegmentCache.cache_key == cache_key,
            SegmentCache.expires_at > datetime.utcnow()
        )
    )
    return row.payload if row else None


def set_segment_cache(session: Session, cache_key: str, stage_name: str, payload: dict, ttl_seconds: int = 86400) -> None:
    row = session.scalar(select(SegmentCache).where(SegmentCache.cache_key == cache_key))
    expires_at = datetime.utcnow() + timedelta(seconds=ttl_seconds)

    if row is None:
        row = SegmentCache(
            cache_key=cache_key,
            stage_name=stage_name,
            payload=payload,
            expires_at=expires_at
        )
        session.add(row)
        return

    row.stage_name = stage_name
    row.payload = payload
    row.expires_at = expires_at
