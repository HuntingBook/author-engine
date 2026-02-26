from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.config import settings


@dataclass
class StripeCheckoutResult:
    checkout_url: str
    external_id: str


def create_checkout_session(*, tenant_id: str, plan_code: str, amount: float, currency: str) -> StripeCheckoutResult:
    # If API key is configured, caller can replace with official SDK flow.
    external_id = f'stripe_{tenant_id}_{plan_code}_{int(datetime.utcnow().timestamp())}'
    checkout_url = (
        f"{settings.stripe_checkout_success_url}"
        f"&provider=stripe&tenant={tenant_id}&plan={plan_code}&amount={amount}&currency={currency}"
    )
    return StripeCheckoutResult(checkout_url=checkout_url, external_id=external_id)


def parse_webhook_event(payload: dict[str, Any]) -> dict[str, Any]:
    data_object = payload.get('data', {}).get('object', {}) if isinstance(payload, dict) else {}
    return {
        'external_id': str(data_object.get('id') or payload.get('id') or ''),
        'status': str((data_object.get('status') or payload.get('status') or 'pending')).upper(),
        'amount': float((data_object.get('amount_total') or payload.get('amount') or 0) / 100 if data_object.get('amount_total') else (payload.get('amount') or 0)),
        'currency': str(data_object.get('currency') or payload.get('currency') or settings.billing_currency),
        'tenant_id': str(data_object.get('metadata', {}).get('tenant_id') or payload.get('tenant_id') or ''),
        'plan_code': str(data_object.get('metadata', {}).get('plan_code') or payload.get('plan_code') or '')
    }
