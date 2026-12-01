"""
Estado das conexões com as APIs externas, para o painel de admin.

Não faz nenhuma chamada (zero custo): combina a configuração (provedor habilitado, credenciais presentes) com o
log de consumo (ProviderCall). As chaves nunca são lidas para exibição: só se existem ou não.
"""

import time
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.module_loading import import_string

from ..models import ProviderCall
from ..providers.base import ProviderError
from ..providers.catalog import CATALOG
from ..providers.http import HttpProvider
from ..providers.pending import PendingProvider
from . import geocoding, http
from .routing import CATALOG as ROUTING_CATALOG

# Estados (rótulo, cor)
OK = ("Funcionando", "green")
UNSTABLE = ("Instável (muitas falhas nas últimas 24 h)", "orange")
FAILING = ("Com falha na última chamada", "red")
QUOTA = ("Cota diária atingida", "red")
IDLE = ("Configurada, ainda sem chamadas", "blue")
NO_KEY = ("Sem credenciais", "gray")
PENDING = ("Credenciais preenchidas, integração pendente", "orange")
OFF = ("Desligada", "gray")

ERROR_TEXT = {
    "auth": "credenciais recusadas pela fonte",
    "retryable": "fonte indisponível ou limite de uso (HTTP 429/5xx)",
    "client_error": "consulta recusada pela fonte",
    "invalid_json": "resposta inválida",
    "Timeout": "sem resposta (timeout)",
    "ConnectionError": "falha de conexão",
}

LABELS = {
    "overpass": "OpenStreetMap: locais (Overpass)",
    "nominatim": "OpenStreetMap: lugares e destinos (Nominatim)",
    "osrm": "OpenStreetMap: rotas (OSRM)",
    "google_places": "Google Places",
    "google_routes": "Google Routes",
    "google_places_photos": "Google Places: fotos",
    "wikimedia_commons": "Wikimedia Commons: fotos",
    "serpapi": "SerpApi (voos)",
}

# O que cada API faz, exibido no admin
DESCRIPTIONS = {
    "nominatim": "Descobre onde fica o destino e busca restaurantes, atrações e hospedagens reais no OpenStreetMap (sem nota nem "
                 "preço). É a alternativa grátis ao Google: sai de cena sozinha quando o Google está ativo. Limite de 1 consulta/s.",
    "overpass": "Busca restaurantes, atrações e hospedagens reais perto do destino, no OpenStreetMap. Traz nome, endereço e "
                "localização, mas não preço nem nota. Grátis.",
    "osrm": "Calcula distância e tempo de deslocamento entre dois lugares, com dados do OpenStreetMap. Grátis, "
            "mas precisa de um servidor OSRM (OSRM_URL).",
    "google_places": "Busca restaurantes, atrações e hospedagens no Google Maps, com nota, avaliações, faixa de preço, "
                     "horários e foto. Pago por consulta (com cota gratuita).",
    "wikimedia_commons": "Completa as fotos dos lugares do OpenStreetMap (até 3 por lugar) com imagens livres do Wikimedia Commons, "
                         "com crédito do autor. Grátis, sem chave.",
    "google_places_photos": "Entrega as fotos dos lugares do Google, uma consulta por foto exibida (cota própria, separada da "
                            "busca de lugares). Pago por consulta (com cota gratuita).",
    "google_routes": "Calcula distância e tempo reais de deslocamento entre dois lugares no Google Maps. "
                     "Pago por consulta (com cota gratuita).",
    "serpapi": "Busca voos e preços no Google Flights para comparação, com compra externa quando disponível.",
    "booking_accommodations": "Hospedagem com diária e disponibilidade do Booking.com. Ainda não integrada: depende de "
                              "contrato de parceiro.",
    "busbud_buses": "Passagens de ônibus com preço e horários (Busbud). Ainda não integrada: depende de cadastro de parceiro.",
    "clickbus_buses": "Passagens de ônibus com preço e horários (ClickBus). Ainda não integrada: depende de acesso comercial.",
    "buson_buses": "Passagens de ônibus com preço e horários (Buson). Ainda não integrada: depende de acesso comercial.",
}

# APIs usadas sem serem provedores de ofertas
# enabled_prefix: a API só conta como ligada se algum provedor com esse prefixo estiver em SEARCH_PROVIDERS
EXTRA_APIS = {
    "nominatim": {"credential_settings": ("OSM_CONTACT",), "enabled_prefix": "osm_"},
    "google_places_photos": {"credential_settings": ("GOOGLE_MAPS_API_KEY",), "enabled_prefix": "google_places"},
    "wikimedia_commons": {"credential_settings": ("OSM_CONTACT",), "enabled_prefix": ("osm_", "nominatim_")},
}


@dataclass
class ApiStatus:
    api: str
    label: str
    providers: list = field(default_factory=list)  # [(apelido, habilitado)]
    credentials: list = field(default_factory=list)  # [(nome da variável, definida?)]
    state: tuple = OFF
    calls_today: int = 0
    daily_limit: int | None = None
    ok_24h: int = 0
    failed_24h: int = 0
    last_call: ProviderCall | None = None
    last_error_text: str = ""
    last_error_at: object = None
    can_test: bool = False
    description: str = ""


def _entries():
    """(apelido, instância, habilitado) de todos os provedores conhecidos, de ofertas e de rotas."""
    enabled = set(settings.SEARCH_PROVIDERS)
    routing_enabled = set(settings.ROUTING_PROVIDERS)
    for alias, path in CATALOG.items():
        provider = import_string(path)()
        if not provider.is_demo:
            yield alias, provider, alias in enabled or path in enabled
    for alias, path in ROUTING_CATALOG.items():
        yield alias, import_string(path)(), alias in routing_enabled or path in routing_enabled


def _pingers():
    """api -> (rótulo, função de teste, credenciais) para as APIs que têm teste de conexão."""
    found = {}
    for _alias, provider, _enabled in _entries():
        if type(provider).ping is not HttpProvider.ping:
            api = getattr(provider, "api_name", provider.name)
            found.setdefault(api, (provider.ping, provider.is_configured, provider.credential_settings))
    found["nominatim"] = (geocoding.ping, lambda: bool(settings.OSM_CONTACT), ("OSM_CONTACT",))
    return found


@dataclass
class CheckResult:
    ok: bool
    message: str


def run_check(api, timeout=10):
    """
    Testa a conexão com UMA chamada mínima. Conta na cota e aparece no log (operação "ping"), e nunca
    inclui credenciais na mensagem. Devolve None se a API não tem teste (integração pendente).
    """
    pinger = _pingers().get(api)
    if pinger is None:
        return None
    ping, is_configured, credentials = pinger
    label = LABELS.get(api, api)
    if not is_configured():
        return CheckResult(False, f"{label}: sem credenciais. Preencha {', '.join(credentials)} no .env e reinicie.")
    started = time.monotonic()
    try:
        ping(timeout)
    except ProviderError as exc:
        return CheckResult(False, f"{label}: falha na conexão. {exc}")
    except (ValueError, KeyError, TypeError):
        return CheckResult(False, f"{label}: a fonte respondeu em formato inesperado.")
    return CheckResult(True, f"{label}: conexão OK ({int((time.monotonic() - started) * 1000)} ms).")


def _credentials(names):
    return [(name, bool(getattr(settings, name, ""))) for name in names]


def collect():
    apis: dict[str, ApiStatus] = {}
    meta: dict[str, dict] = {}
    for alias, provider, enabled in _entries():
        api = getattr(provider, "api_name", provider.name)
        status = apis.setdefault(api, ApiStatus(api=api, label=LABELS.get(api, provider.label)))
        status.providers.append((alias, enabled))
        for name in provider.credential_settings:
            if name not in dict(status.credentials):
                status.credentials.append((name, bool(getattr(settings, name, ""))))
        info = meta.setdefault(api, {"enabled": False, "configured": False, "pending": False})
        info["enabled"] |= enabled
        info["configured"] |= enabled and provider.is_configured()
        info["pending"] |= enabled and provider.is_configured() and isinstance(provider, PendingProvider)
    for api, extra in EXTRA_APIS.items():
        prefixes = (extra["enabled_prefix"],) if isinstance(extra["enabled_prefix"], str) else extra["enabled_prefix"]
        enabled = any(str(alias).startswith(prefixes) for alias in settings.SEARCH_PROVIDERS)
        enabled = enabled and (settings.WIKIMEDIA_PHOTOS or api != "wikimedia_commons")
        if api in apis:  # já listada por seus próprios provedores: só soma o uso interno
            meta[api]["enabled"] |= enabled
            meta[api]["configured"] |= enabled and all(ok for _, ok in apis[api].credentials)
            continue
        apis[api] = ApiStatus(api=api, label=LABELS[api], providers=[("uso interno dos provedores " + "/".join(prefixes) + "*", enabled)],
                              credentials=_credentials(extra["credential_settings"]))
        meta[api] = {"enabled": enabled, "configured": all(ok for _, ok in apis[api].credentials), "pending": False}

    now = timezone.now()
    day_start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    last_24h = {
        row["provider"]: row
        for row in ProviderCall.objects.filter(created_at__gte=now - timedelta(hours=24))
        .values("provider")
        .annotate(n_ok=Count("id", filter=Q(ok=True)), n_failed=Count("id", filter=Q(ok=False)))
    }
    testable = _pingers()
    for api, status in apis.items():
        info = meta[api]
        status.can_test = api in testable
        status.description = DESCRIPTIONS.get(api, "")
        status.daily_limit = settings.PROVIDER_DAILY_LIMITS.get(api)
        status.calls_today = http.calls_today(api)
        row = last_24h.get(api, {})
        status.ok_24h, status.failed_24h = row.get("n_ok", 0), row.get("n_failed", 0)
        calls = ProviderCall.objects.filter(provider=api)
        status.last_call = calls.first()
        failure = calls.filter(ok=False).first()
        if failure:
            detail = ERROR_TEXT.get(failure.error, failure.error or "falha")
            status.last_error_text = f"{detail}" + (f" (HTTP {failure.status_code})" if failure.status_code else "")
            status.last_error_at = failure.created_at
        status.state = _state(status, info)
    return sorted(apis.values(), key=lambda s: (s.state in (OFF, NO_KEY), s.label))


def _state(status, info):
    if not info["enabled"]:
        return OFF
    if not info["configured"]:
        return NO_KEY
    if info["pending"]:
        return PENDING
    if status.daily_limit is not None and status.calls_today >= status.daily_limit:
        return QUOTA
    if status.last_call is None:
        return IDLE
    if not status.last_call.ok:
        return FAILING
    total = status.ok_24h + status.failed_24h
    if total >= 4 and status.failed_24h / total > 0.5:
        return UNSTABLE
    return OK
