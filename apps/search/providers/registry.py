"""Carrega os provedores ativos definidos em settings.SEARCH_PROVIDERS."""

from functools import lru_cache

from django.conf import settings
from django.utils.module_loading import import_string

from .catalog import resolve


@lru_cache
def _load(entries):
    return tuple(import_string(resolve(entry))() for entry in entries)


def get_providers():
    """
    Provedores que devem rodar, na ordem configurada.

    - Provedores reais sem credenciais são ignorados.
    - Os que declaram `replaced_by` saem quando o substituto está ativo (ex.: Google Places de hospedagens, sem
      preço, quando o Google Hotels está ligado).
    - Os de reserva (is_fallback, ex.: Nominatim) só entram para serviços que nenhum provedor real principal
      (ex.: Google Places) cobre, para não duplicar os mesmos lugares.
    - Os de demonstração só entram para serviços que nenhum provedor real ativo cobre,
      assim os dados fictícios deixam de aparecer à medida que as integrações são ativadas.
    - Com alguma fonte real ativa, a demonstração dos serviços em HIDE_DEMO_WHEN_REAL (ônibus) também sai.
    """
    configured = [p for p in _load(tuple(settings.SEARCH_PROVIDERS)) if p.is_demo or p.is_configured()]
    active = {p.name for p in configured}
    configured = [p for p in configured if not set(p.replaced_by) & active]
    primary = {s for p in configured if not p.is_demo and not p.is_fallback for s in p.services}
    configured = [p for p in configured if not (p.is_fallback and set(p.services) & primary)]
    covered = {s for p in configured if not p.is_demo for s in p.services}
    if covered:  # há dados reais: estes serviços não completam a pesquisa com ofertas fictícias
        covered |= set(settings.HIDE_DEMO_WHEN_REAL)
    return [p for p in configured if not (p.is_demo and set(p.services) & covered)]


def get_all_providers():
    """Todos os provedores habilitados (mesmo sem credenciais), para tarefas de manutenção."""
    return list(_load(tuple(settings.SEARCH_PROVIDERS)))


def get_provider(name):
    return next((p for p in _load(tuple(settings.SEARCH_PROVIDERS)) if p.name == name), None)


def clear_cache():
    _load.cache_clear()
