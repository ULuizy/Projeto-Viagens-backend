"""
Cliente da OpenAI (Chat Completions) para o assistente de roteiros.

Segue as mesmas regras dos demais fornecedores: toda chamada passa por `http.request_json` (timeout, retry limitado,
cota diária em PROVIDER_DAILY_LIMITS["openai"] e log de consumo em ProviderCall, sem credenciais). A chave só existe
no backend. Pede resposta em JSON (`response_format=json_object`) e devolve o objeto já decodificado; quem chama
valida o conteúdo, porque a saída do modelo nunca é confiável por padrão.

Documentação: https://platform.openai.com/docs/api-reference/chat/create
"""

import json

from django.conf import settings

from ..providers.base import ProviderError
from . import http

PROVIDER = "openai"


def is_configured():
    return bool(settings.OPENAI_API_KEY)


def _headers():
    return {"Authorization": f"Bearer {settings.OPENAI_API_KEY}"}


def chat_json(system, user, *, max_tokens=900, temperature=0.4):
    """Uma chamada de chat que devolve um dict (JSON). Levanta ProviderError se faltar chave ou a resposta for inválida."""
    if not is_configured():
        raise ProviderError("Fonte sem credenciais configuradas.")
    data = http.request_json(
        PROVIDER, "chat", "POST", f"{settings.OPENAI_URL.rstrip('/')}/chat/completions",
        json={
            "model": settings.OPENAI_MODEL,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_object"},
            "max_tokens": max_tokens,
            "temperature": temperature,
        },
        headers=_headers(), timeout=settings.OPENAI_TIMEOUT, attempts=2,
    )
    try:
        content = data["choices"][0]["message"]["content"]
        parsed = json.loads(content)
    except (KeyError, IndexError, TypeError, ValueError):
        raise ProviderError("Resposta inválida da fonte.") from None
    if not isinstance(parsed, dict):
        raise ProviderError("Resposta inválida da fonte.")
    return parsed


def ping(timeout):
    """Teste do admin: lista os modelos (não gera texto, não consome tokens)."""
    if not is_configured():
        raise ProviderError("Fonte sem credenciais configuradas.")
    http.request_json(PROVIDER, "ping", "GET", f"{settings.OPENAI_URL.rstrip('/')}/models", headers=_headers(), timeout=timeout, attempts=1)
