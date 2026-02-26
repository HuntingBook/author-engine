from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.models import AgentRun, AgentRunEvent


def append_run_event(
    session: Session,
    run: AgentRun,
    *,
    node_id: str,
    message: str,
    level: str = 'info',
    payload: dict[str, Any] | None = None,
    created_at: datetime | None = None
) -> None:
    if not run.id:
        return
    event = AgentRunEvent(
        tenant_id=run.tenant_id,
        run_id=run.id,
        node_id=(node_id or 'scheduler').strip().lower(),
        level=(level or 'info').strip().lower(),
        message=message,
        payload=payload,
        created_at=created_at or datetime.utcnow()
    )
    session.add(event)
