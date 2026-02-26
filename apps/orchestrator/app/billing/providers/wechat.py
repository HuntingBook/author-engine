from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.config import settings


@dataclass
class WechatCheckoutResult:
    checkout_url: str
    external_id: str


def create_checkout_order(*, tenant_id: str, plan_code: str, amount: float, currency: str) -> WechatCheckoutResult:
    external_id = f'wechat_{tenant_id}_{plan_code}_{int(datetime.utcnow().timestamp())}'
    checkout_url = (
        f"https://pay.weixin.qq.com/index.php/core/home/login?out_trade_no={external_id}"
        f"&body={plan_code}&fee={amount}&currency={currency}&tenant_id={tenant_id}"
    )
    return WechatCheckoutResult(checkout_url=checkout_url, external_id=external_id)


def parse_notify_payload(payload: dict[str, Any]) -> dict[str, Any]:
    amount = payload.get('amount') or {}
    return {
        'external_id': str(payload.get('out_trade_no') or payload.get('transaction_id') or ''),
        'status': str(payload.get('trade_state') or payload.get('status') or 'PENDING').upper(),
        'amount': float((amount.get('total') or payload.get('amount') or 0) / 100 if amount.get('total') else (payload.get('amount') or 0)),
        'currency': str(amount.get('currency') or payload.get('currency') or settings.billing_currency),
        'tenant_id': str((payload.get('attach') or {}).get('tenant_id') if isinstance(payload.get('attach'), dict) else payload.get('tenant_id') or ''),
        'plan_code': str((payload.get('attach') or {}).get('plan_code') if isinstance(payload.get('attach'), dict) else payload.get('plan_code') or '')
    }
