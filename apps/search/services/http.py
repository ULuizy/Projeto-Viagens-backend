"""
Cliente HTTP único para os fornecedores externos.

Concentra, em um só lugar: timeout, tentativas limitadas com backoff, tradução de
falhas HTTP em ProviderError/TemporaryProviderError, cota diária e intervalo mínimo
entre chamadas (controle de custo e de limites do fornecedor) e o registro de consumo
(ProviderCall). Credenciais ficam só nos cabeçalhos/parâmetros da chamada e nunca são
registradas nem aparecem em mensagens de erro.
"""

import logging
import time

import requests
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from ..models import ProviderCall
from ..providers.base import ProviderError, TemporaryProviderError

logger = logging.getLogger(__name__)

MAX_WAIT_SECONDS = 5


def calls_today(provider):
    start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    return ProviderCall.objects.filter(provider=provider, created_at__gte=start).count()


def check_quota(provider):
    limit = settings.PROVIDER_DAILY_LIMITS.get(provider)
    if limit is not None and calls_today(provider) >= limit:
        raise ProviderError("Limite diário de consultas à fonte atingido; tente novamente amanhã.")


def _block_key(provider):
    return f"provider-blocked:{provider}"


def block(provider):
    """Credencial ou permissão recusada: pausa as chamadas, que falhariam e ainda gastariam cota."""
    if settings.PROVIDER_AUTH_BLOCK_SECONDS > 0:
        cache.set(_block_key(provider), 1, timeout=settings.PROVIDER_AUTH_BLOCK_SECONDS)


def check_blocked(provider, operation):
    # O teste de conexão do admin sempre passa: é como se confirma que a configuração foi corrigida.
    if operation != "ping" and cache.get(_block_key(provider)):
        raise ProviderError("Credenciais da fonte inválidas ou sem permissão.")


def mark_refused(provider):
    """Para fontes que recusam com HTTP 200 (erro no corpo): corrige o último registro e pausa as chamadas."""
    last = ProviderCall.objects.filter(provider=provider).first()
    if last:
        ProviderCall.objects.filter(pk=last.pk).update(ok=False, error="auth")
    block(provider)


def wait_turn(provider, min_interval):
    """Garante o intervalo mínimo entre chamadas ao fornecedor (ex.: Nominatim = 1/s para todo o app)."""
    if not min_interval:
        return
    key = f"provider-turn:{provider}"
    deadline = time.monotonic() + MAX_WAIT_SECONDS
    while not cache.add(key, 1, timeout=max(int(min_interval), 1) if min_interval >= 1 else 1):
        if time.monotonic() > deadline:
            raise TemporaryProviderError("Fonte ocupada; tente novamente em instantes.")
        time.sleep(min(min_interval, 0.25))


def _log(provider, operation, started, status_code=None, ok=False, error=""):
    duration = int((time.monotonic() - started) * 1000)
    ProviderCall.objects.create(
        provider=provider, operation=operation, status_code=status_code, ok=ok, duration_ms=duration, error=error[:120]
    )
    logger.info("provider=%s op=%s status=%s ms=%s", provider, operation, status_code or error or "-", duration)


def _refused(response, message):
    error = ProviderError(message)
    error.status_code = response.status_code
    try:
        error.payload = response.json()
    except ValueError:
        error.payload = None
    return error


def request_json(
    provider, operation, method, url, *, params=None, json=None, data=None, headers=None,
    timeout=None, attempts=None, min_interval=0, expect_json=True,
):
    """Executa a chamada e devolve o JSON (ou o Response quando expect_json=False)."""
    timeout = timeout or settings.SEARCH_PROVIDER_TIMEOUT
    attempts = max(attempts or settings.SEARCH_PROVIDER_MAX_ATTEMPTS, 1)
    check_blocked(provider, operation)
    for attempt in range(1, attempts + 1):
        check_quota(provider)
        wait_turn(provider, min_interval)
        started = time.monotonic()
        try:
            response = requests.request(
                method, url, params=params, json=json, data=data, headers=headers, timeout=timeout,
                allow_redirects=False,
            )
        except (requests.Timeout, requests.ConnectionError) as exc:
            _log(provider, operation, started, error=type(exc).__name__)
            if attempt == attempts:
                raise TemporaryProviderError("Fonte sem resposta.") from None
            time.sleep(settings.SEARCH_PROVIDER_BACKOFF_SECONDS * 2 ** (attempt - 1))
            continue
        except requests.RequestException as exc:
            _log(provider, operation, started, error=type(exc).__name__)
            raise ProviderError("Falha ao consultar a fonte.") from None

        code = response.status_code
        if code == 429 or code >= 500:
            _log(provider, operation, started, status_code=code, error="retryable")
            if attempt == attempts:
                raise TemporaryProviderError("Fonte indisponível ou com limite de uso atingido.")
            retry_after = response.headers.get("Retry-After", "")
            delay = int(retry_after) if retry_after.isdigit() else settings.SEARCH_PROVIDER_BACKOFF_SECONDS * 2 ** (attempt - 1)
            time.sleep(min(delay, 30))
            continue
        if code in (401, 403):
            _log(provider, operation, started, status_code=code, error="auth")
            block(provider)
            raise _refused(response, "Credenciais da fonte inválidas ou sem permissão.")
        if not expect_json and code < 400:
            _log(provider, operation, started, status_code=code, ok=True)
            return response
        if code >= 400:
            _log(provider, operation, started, status_code=code, error="client_error")
            raise _refused(response, f"A fonte recusou a consulta (HTTP {code}).")
        try:
            payload = response.json()
        except ValueError:
            _log(provider, operation, started, status_code=code, error="invalid_json")
            raise ProviderError("Resposta inválida da fonte.") from None
        _log(provider, operation, started, status_code=code, ok=True)
        if operation == "ping":
            cache.delete(_block_key(provider))
        return payload
    raise TemporaryProviderError("Fonte indisponível.")  # pragma: no cover
