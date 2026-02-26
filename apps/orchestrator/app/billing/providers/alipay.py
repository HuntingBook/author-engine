from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.config import settings


@dataclass
class AlipayCheckoutResult:
    checkout_url: str
    external_id: str


def create_checkout_page(*, tenant_id: str, plan_code: str, amount: float, currency: str) -> AlipayCheckoutResult:
    external_id = f'alipay_{tenant_id}_{plan_code}_{int(datetime.utcnow().timestamp())}'
    checkout_url = (
        f"{settings.alipay_gateway}?subject={plan_code}&out_trade_no={external_id}"
        f"&total_amount={amount}&currency={currency}&tenant_id={tenant_id}"
    )
    return AlipayCheckoutResult(checkout_url=checkout_url, external_id=external_id)


def parse_notify_payload(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        'external_id': str(payload.get('out_trade_no') or payload.get('trade_no') or ''),
        'status': str(payload.get('trade_status') or payload.get('status') or 'PENDING').upper(),
        'amount': float(payload.get('total_amount') or payload.get('amount') or 0),
        'currency': str(payload.get('currency') or settings.billing_currency),
        'tenant_id': str(payload.get('tenant_id') or ''),
        'plan_code': str(payload.get('plan_code') or '')
    }
