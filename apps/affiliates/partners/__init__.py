"""Registro dos parceiros de afiliados. Para adicionar um, veja o roteiro em `base.py`."""

from .hoteis_com import HoteisComPartner

REGISTRY = {partner.key: partner for partner in (HoteisComPartner(),)}


def enabled_partners(category=None):
    """Parceiros ligados em AFFILIATE_PARTNERS (e que atendem a categoria, se informada)."""
    return [p for p in REGISTRY.values() if p.is_enabled() and (category is None or category in p.categories)]


def get_partner(key):
    partner = REGISTRY.get(key)
    return partner if partner and partner.is_enabled() else None
