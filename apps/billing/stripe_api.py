"""
Cliente mínimo da API do Stripe (REST), usando o HTTP único do projeto (timeout, retry, log sem credenciais).

Documentação: https://docs.stripe.com/api. Toda escrita leva `Idempotency-Key`, então repetir não cobra duas vezes.
Chave de produção só é aceita com STRIPE_ALLOW_LIVE=True: em desenvolvimento usa-se a área restrita (sandbox).
"""

import hashlib
import hmac
import json
import logging
import time
import uuid
from urllib.parse import quote

from django.conf import settings
from django.views.decorators.debug import sensitive_variables
from rest_framework.exceptions import APIException

from apps.search.providers.base import ProviderError
from apps.search.services import http

logger = logging.getLogger(__name__)

PROVIDER = "stripe"
SIGNATURE_TOLERANCE = 300


class BillingUnavailable(APIException):
    status_code = 503
    default_code = "billing_unavailable"
    default_detail = "O pagamento não está disponível agora."


class BillingFailed(APIException):
    status_code = 502
    default_code = "billing_failed"
    default_detail = "O Stripe não conseguiu concluir o pedido. Tente novamente em instantes."


class InvalidSignature(APIException):
    status_code = 400
    default_code = "invalid_signature"
    default_detail = "Assinatura do webhook inválida."


def live_key():
    return settings.STRIPE_SECRET_KEY.startswith(("sk_live_", "rk_live_"))


def enabled():
    key = settings.STRIPE_SECRET_KEY
    return bool(key) and (settings.STRIPE_ALLOW_LIVE or not live_key())


def _form(data, prefix=""):
    """{"a": {"b": [1]}} → {"a[b][0]": 1}, o formato que a API espera."""
    if isinstance(data, dict):
        items = data.items()
    elif isinstance(data, (list, tuple)):
        items = enumerate(data)
    else:
        return {prefix: str(data).lower() if isinstance(data, bool) else data}
    result = {}
    for key, value in items:
        if value is not None:
            result.update(_form(value, f"{prefix}[{key}]" if prefix else str(key)))
    return result


@sensitive_variables()
def request(operation, method, path, data=None, params=None, idempotency_key=None):
    if not enabled():
        raise BillingUnavailable
    headers = {"Authorization": f"Bearer {settings.STRIPE_SECRET_KEY}", "Stripe-Version": settings.STRIPE_API_VERSION}
    if method == "POST":
        headers["Idempotency-Key"] = idempotency_key or str(uuid.uuid4())
    try:
        return http.request_json(
            PROVIDER, operation, method, f"{settings.STRIPE_API_URL}{path}",
            data=_form(data) if data else None, params=_form(params) if params else None,
            headers=headers, timeout=settings.STRIPE_TIMEOUT,
        )
    except ProviderError as exc:
        error = (getattr(exc, "payload", None) or {}).get("error") or {}
        # Só tipo, código e parâmetro: a mensagem do Stripe pode citar dados do cliente.
        logger.warning("Stripe recusou %s: type=%s code=%s param=%s", operation, error.get("type"), error.get("code"), error.get("param"))
        failure = BillingFailed()
        failure.stripe_code = error.get("code")
        raise failure from None


def get(operation, path, **params):
    return request(operation, "GET", path, params=params or None)


def path_id(value):
    return quote(str(value), safe="")


@sensitive_variables()
def verify_event(payload, header):
    """Confere o cabeçalho Stripe-Signature (HMAC-SHA256 de "t.corpo") e devolve o evento."""
    secrets_ = settings.STRIPE_WEBHOOK_SECRETS
    if not secrets_:
        raise BillingUnavailable
    parts = [item.strip().partition("=") for item in (header or "").split(",")]
    timestamp = next((v for k, _, v in parts if k == "t"), "")
    signatures = [v for k, _, v in parts if k == "v1"]
    if not timestamp.isdigit() or not signatures or abs(time.time() - int(timestamp)) > SIGNATURE_TOLERANCE:
        raise InvalidSignature
    signed = timestamp.encode() + b"." + payload
    expected = [hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest() for secret in secrets_]
    if not any(hmac.compare_digest(e.encode(), s.encode()) for e in expected for s in signatures):
        raise InvalidSignature
    try:
        event = json.loads(payload)
        event["id"], event["type"], event["data"]["object"]
    except (ValueError, KeyError, TypeError):
        raise InvalidSignature from None
    return event
