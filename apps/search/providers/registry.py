"""Carrega os provedores ativos definidos em settings.SEARCH_PROVIDERS."""

from functools import lru_cache

from django.conf import settings
from django.utils.module_loading import import_string


@lru_cache
def _load(paths):
    return tuple(import_string(path)() for path in paths)


def get_providers():
    return _load(tuple(settings.SEARCH_PROVIDERS))


def clear_cache():
    _load.cache_clear()
