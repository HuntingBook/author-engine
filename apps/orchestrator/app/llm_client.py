from __future__ import annotations

import hashlib
import random
import time
from dataclasses import dataclass
from datetime import datetime

import httpx
from redis import Redis
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.models import PromptCache


@dataclass
class LLMResult:
    content: str
    token_in: int
    token_out: int
    cost_usd: float


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _estimated_cost(model: str, token_in: int, token_out: int) -> float:
    # Rough in-app cost modeling; external billing still source of truth.
    high = {'gpt-4.1'}
    if model in high:
        return round((token_in / 1000) * 0.01 + (token_out / 1000) * 0.03, 6)
    return round((token_in / 1000) * 0.002 + (token_out / 1000) * 0.004, 6)


def _prompt_hash(system_prompt: str, user_prompt: str, model: str, temperature: float) -> str:
    joined = (
        f'{settings.active_llm_provider()}\n---\n'
        f'{system_prompt}\n---\n{user_prompt}\n---\n{model}\n---\n{temperature:.3f}'
    )
    return hashlib.sha256(joined.encode('utf-8')).hexdigest()


def complete_cached(
    session: Session,
    redis_client: Redis,
    system_prompt: str,
    user_prompt: str,
    model: str,
    role: str = 'writer',
    use_cache: bool = True,
    temperature: float = 0.4
) -> LLMResult:
    prompt_hash = _prompt_hash(system_prompt, user_prompt, model, temperature)

    redis_key = f'prompt-cache:{prompt_hash}'
    if use_cache:
        redis_hit = redis_client.get(redis_key)
        if redis_hit:
            content = redis_hit.decode('utf-8')
            return LLMResult(
                content=content,
                token_in=_estimate_tokens(system_prompt + user_prompt),
                token_out=_estimate_tokens(content),
                cost_usd=0
            )

        db_hit = session.scalar(select(PromptCache).where(PromptCache.prompt_hash == prompt_hash))
        if db_hit:
            redis_client.setex(redis_key, settings.cache_ttl_seconds, db_hit.response_text)
            return LLMResult(
                content=db_hit.response_text,
                token_in=_estimate_tokens(system_prompt + user_prompt),
                token_out=_estimate_tokens(db_hit.response_text),
                cost_usd=0
            )

    content = _call_external_llm(
        redis_client=redis_client,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        model=model,
        role=role,
        temperature=temperature
    )
    if use_cache:
        # Concurrent workers may produce the same hash at nearly the same time.
        # Keep the outer transaction alive by containing duplicate-key errors here.
        try:
            with session.begin_nested():
                prompt_cache = PromptCache(prompt_hash=prompt_hash, response_text=content, model_name=model)
                session.add(prompt_cache)
                session.flush()
        except IntegrityError:
            pass
        redis_client.setex(redis_key, settings.cache_ttl_seconds, content)

    token_in = _estimate_tokens(system_prompt + user_prompt)
    token_out = _estimate_tokens(content)
    return LLMResult(
        content=content,
        token_in=token_in,
        token_out=token_out,
        cost_usd=_estimated_cost(model, token_in, token_out)
    )


_SLOT_ACQUIRE_LUA = """
local key = KEYS[1]
local now_ts = tonumber(ARGV[1])
local limit = tonumber(ARGV[2])
local owner = ARGV[3]
local ttl_seconds = tonumber(ARGV[4])
redis.call('ZREMRANGEBYSCORE', key, '-inf', now_ts)
local count = redis.call('ZCARD', key)
if count < limit then
  redis.call('ZADD', key, now_ts + ttl_seconds, owner)
  redis.call('EXPIRE', key, math.ceil(ttl_seconds + 5))
  return 1
end
return 0
"""

_SLOT_RELEASE_LUA = """
local key = KEYS[1]
local owner = ARGV[1]
redis.call('ZREM', key, owner)
if redis.call('ZCARD', key) == 0 then
  redis.call('DEL', key)
end
return 1
"""


def _retry_delay_seconds(attempt: int) -> float:
    base = max(settings.llm_retry_base_seconds, 0.1)
    cap = max(settings.llm_retry_max_seconds, base)
    # Full-jitter backoff: random(0, min(cap, base*2^(attempt-1)))
    upper = min(cap, base * (2 ** max(attempt - 1, 0)))
    return random.uniform(0, upper)


def _is_retryable_error(exc: Exception) -> bool:
    if isinstance(exc, RuntimeError):
        msg = str(exc).lower()
        return 'queue wait timeout' in msg or 'circuit open' in msg
    if isinstance(exc, (httpx.TimeoutException, httpx.TransportError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return code == 429 or code == 408 or code >= 500
    return False


def _slot_key(provider: str, model: str, role: str) -> str:
    return f'llm:slot:{provider}:{model}:{role}'


def _adaptive_limit_key(provider: str, model: str, role: str) -> str:
    return f'llm:adaptive:limit:{provider}:{model}:{role}'


def _adaptive_bump_key(provider: str, model: str, role: str) -> str:
    return f'llm:adaptive:bump:{provider}:{model}:{role}'


def _breaker_open_key(provider: str, model: str, role: str) -> str:
    return f'llm:circuit:open:{provider}:{model}:{role}'


def _breaker_fail_key(provider: str, model: str, role: str) -> str:
    return f'llm:circuit:fail:{provider}:{model}:{role}'


def _adaptive_bounds(role: str) -> tuple[float, float, float]:
    base = float(max(1, settings.llm_concurrency_for_role(role)))
    min_ratio = max(0.1, float(settings.llm_adaptive_min_ratio))
    max_ratio = max(min_ratio, float(settings.llm_adaptive_max_ratio))
    min_limit = max(1.0, base * min_ratio)
    max_limit = max(min_limit, base * max_ratio)
    return min_limit, max_limit, base


def _adaptive_limit(
    redis_client: Redis,
    *,
    provider: str,
    model: str,
    role: str
) -> int:
    base_limit = max(1, settings.llm_concurrency_for_role(role))
    if not settings.llm_adaptive_enabled:
        return base_limit

    key = _adaptive_limit_key(provider, model, role)
    ttl = max(30, int(settings.llm_adaptive_state_ttl_seconds))
    min_limit, max_limit, base = _adaptive_bounds(role)
    raw = redis_client.get(key)
    if raw is None:
        redis_client.setex(key, ttl, f'{base:.3f}')
        return int(round(base))
    try:
        current = float(raw.decode('utf-8'))
    except Exception:
        current = base
    current = max(min_limit, min(max_limit, current))
    redis_client.setex(key, ttl, f'{current:.3f}')
    return max(1, int(round(current)))


def _aimd_on_success(
    redis_client: Redis,
    *,
    provider: str,
    model: str,
    role: str
) -> None:
    if not settings.llm_adaptive_enabled:
        return
    bump_key = _adaptive_bump_key(provider, model, role)
    cooldown = max(1, int(settings.llm_adaptive_cooldown_seconds))
    # Throttle additive increase cadence to avoid oscillation.
    if not bool(redis_client.set(bump_key, '1', nx=True, ex=cooldown)):
        return
    key = _adaptive_limit_key(provider, model, role)
    ttl = max(30, int(settings.llm_adaptive_state_ttl_seconds))
    min_limit, max_limit, base = _adaptive_bounds(role)
    raw = redis_client.get(key)
    try:
        current = float(raw.decode('utf-8')) if raw is not None else base
    except Exception:
        current = base
    step = max(0.05, float(settings.llm_adaptive_increase_step))
    next_value = max(min_limit, min(max_limit, current + step))
    redis_client.setex(key, ttl, f'{next_value:.3f}')


def _aimd_on_failure(
    redis_client: Redis,
    *,
    provider: str,
    model: str,
    role: str
) -> None:
    if not settings.llm_adaptive_enabled:
        return
    key = _adaptive_limit_key(provider, model, role)
    ttl = max(30, int(settings.llm_adaptive_state_ttl_seconds))
    min_limit, max_limit, base = _adaptive_bounds(role)
    raw = redis_client.get(key)
    try:
        current = float(raw.decode('utf-8')) if raw is not None else base
    except Exception:
        current = base
    factor = min(0.95, max(0.1, float(settings.llm_adaptive_decrease_factor)))
    next_value = max(min_limit, min(max_limit, current * factor))
    redis_client.setex(key, ttl, f'{next_value:.3f}')


def _acquire_slot(
    redis_client: Redis,
    *,
    provider: str,
    model: str,
    role: str,
    owner: str
) -> bool:
    key = _slot_key(provider, model, role)
    limit = _adaptive_limit(redis_client, provider=provider, model=model, role=role)
    ttl_seconds = max(float(settings.llm_slot_ttl_seconds), 15.0)
    deadline = time.monotonic() + max(settings.llm_semaphore_wait_seconds, 0.1)
    while time.monotonic() < deadline:
        now_ts = time.time()
        ok = redis_client.eval(
            _SLOT_ACQUIRE_LUA,
            1,
            key,
            str(now_ts),
            str(limit),
            owner,
            str(ttl_seconds)
        )
        if int(ok or 0) == 1:
            return True
        time.sleep(0.05)
    return False


def _release_slot(
    redis_client: Redis,
    *,
    provider: str,
    model: str,
    role: str,
    owner: str
) -> None:
    key = _slot_key(provider, model, role)
    try:
        redis_client.eval(_SLOT_RELEASE_LUA, 1, key, owner)
    except Exception:
        # Best-effort release; TTL auto-cleans stale slots on crash.
        redis_client.zrem(key, owner)


def _record_failure(redis_client: Redis, *, provider: str, model: str, role: str) -> None:
    fail_key = _breaker_fail_key(provider, model, role)
    open_key = _breaker_open_key(provider, model, role)
    threshold = max(1, int(settings.llm_circuit_breaker_threshold))
    cooldown = max(1, int(settings.llm_circuit_breaker_cooldown_seconds))
    count = redis_client.incr(fail_key)
    if count == 1:
        redis_client.expire(fail_key, cooldown)
    if count >= threshold:
        open_until = time.time() + cooldown
        redis_client.setex(open_key, cooldown, f'{open_until:.3f}')
        redis_client.delete(fail_key)


def _reset_breaker(redis_client: Redis, *, provider: str, model: str, role: str) -> None:
    redis_client.delete(_breaker_fail_key(provider, model, role))
    redis_client.delete(_breaker_open_key(provider, model, role))


def _raise_if_circuit_open(redis_client: Redis, *, provider: str, model: str, role: str) -> None:
    raw = redis_client.get(_breaker_open_key(provider, model, role))
    if not raw:
        return
    try:
        open_until = float(raw.decode('utf-8'))
    except Exception:
        return
    now = time.time()
    if open_until > now:
        remaining = max(open_until - now, 0.0)
        raise RuntimeError(f'LLM circuit open for {provider}/{model}/{role}, retry after {remaining:.1f}s')


def _call_external_llm(
    *,
    redis_client: Redis,
    system_prompt: str,
    user_prompt: str,
    model: str,
    role: str,
    temperature: float
) -> str:
    api_key = settings.effective_llm_api_key()
    api_base = settings.effective_llm_api_base()
    if api_key in {'', 'replace_me'}:
        return _fallback_content(user_prompt)

    provider = settings.active_llm_provider()
    owner = f'{time.time():.6f}:{hash((model, role, user_prompt[:80]))}:{random.randint(1000, 9999)}'

    payload = {
        'model': model,
        'messages': [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user', 'content': user_prompt}
        ],
        'temperature': temperature
    }

    max_attempts = max(1, int(settings.llm_max_attempts))
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        slot_acquired = False
        try:
            _raise_if_circuit_open(redis_client, provider=provider, model=model, role=role)
            slot_acquired = _acquire_slot(
                redis_client,
                provider=provider,
                model=model,
                role=role,
                owner=owner
            )
            if not slot_acquired:
                raise RuntimeError(
                    f'LLM queue wait timeout ({provider}/{model}/{role}); '
                    f'wait={settings.llm_semaphore_wait_seconds}s'
                )

            with httpx.Client(timeout=settings.llm_timeout_seconds) as client:
                response = client.post(
                    f'{api_base}/chat/completions',
                    headers={'Authorization': f'Bearer {api_key}'},
                    json=payload
                )
                response.raise_for_status()
                data = response.json()
            _reset_breaker(redis_client, provider=provider, model=model, role=role)
            _aimd_on_success(redis_client, provider=provider, model=model, role=role)
            content = data['choices'][0]['message']['content']
            return str(content)
        except Exception as exc:
            last_exc = exc
            retryable = _is_retryable_error(exc)
            if retryable:
                _record_failure(redis_client, provider=provider, model=model, role=role)
                _aimd_on_failure(redis_client, provider=provider, model=model, role=role)
            if not retryable or attempt >= max_attempts:
                raise
            time.sleep(_retry_delay_seconds(attempt))
        finally:
            if slot_acquired:
                _release_slot(
                    redis_client,
                    provider=provider,
                    model=model,
                    role=role,
                    owner=owner
                )

    if last_exc is not None:
        raise last_exc
    raise RuntimeError('LLM call failed unexpectedly')


def get_llm_adaptive_snapshot(redis_client: Redis) -> dict:
    provider = settings.active_llm_provider()
    roles = ['writer', 'reviewer', 'struct', 'parser', 'formatter']
    now = time.time()
    role_rows: list[dict] = []

    for role in roles:
        model = settings.llm_model_for_role(role)
        base_limit = max(1, settings.llm_concurrency_for_role(role))
        adaptive_limit = float(base_limit)
        if settings.llm_adaptive_enabled:
            raw_limit = redis_client.get(_adaptive_limit_key(provider, model, role))
            if raw_limit:
                try:
                    adaptive_limit = float(raw_limit.decode('utf-8'))
                except Exception:
                    adaptive_limit = float(base_limit)
        min_limit, max_limit, _ = _adaptive_bounds(role)
        adaptive_limit = max(min_limit, min(max_limit, adaptive_limit))
        effective_limit = max(1, int(round(adaptive_limit)))

        slot_in_use = int(redis_client.zcard(_slot_key(provider, model, role)))

        breaker_open = False
        retry_after_seconds = 0.0
        open_raw = redis_client.get(_breaker_open_key(provider, model, role))
        if open_raw:
            try:
                open_until = float(open_raw.decode('utf-8'))
                if open_until > now:
                    breaker_open = True
                    retry_after_seconds = max(open_until - now, 0.0)
            except Exception:
                pass

        fail_raw = redis_client.get(_breaker_fail_key(provider, model, role))
        try:
            consecutive_failures = int((fail_raw or b'0').decode('utf-8'))
        except Exception:
            consecutive_failures = 0

        role_rows.append(
            {
                'role': role,
                'provider': provider,
                'model': model,
                'baseLimit': base_limit,
                'adaptiveLimit': round(float(adaptive_limit), 3),
                'effectiveLimit': effective_limit,
                'inUse': slot_in_use,
                'utilization': round((slot_in_use / effective_limit) * 100.0, 2) if effective_limit > 0 else 0.0,
                'circuitOpen': breaker_open,
                'retryAfterSeconds': round(float(retry_after_seconds), 2),
                'consecutiveFailures': consecutive_failures
            }
        )

    return {
        'adaptiveEnabled': bool(settings.llm_adaptive_enabled),
        'roles': role_rows,
        'updatedAt': datetime.utcnow().isoformat()
    }


def _fallback_content(user_prompt: str) -> str:
    return (
        '## 第1章：课程核心框架\n\n'
        '### 理解系统边界 (Understanding System Boundaries)\n\n'
        '当我们设计一套面向生产环境的内容系统时，第一步不是立即扩展功能，而是先定义系统边界。'
        '边界决定了数据从哪里来、如何被加工、以及何时可以被信任。\n\n'
        '至此，我们完成了边界定义。接下来，我们将进入流程编排层，确保这些边界能够在执行中被持续贯彻。\n'
        '这为下一节关于执行策略与回退机制奠定了统一语境。\n\n'
        f'<!-- fallback source hash: {hash(user_prompt)} -->'
    )
