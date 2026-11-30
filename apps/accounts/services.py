"""Emissão e revogação de tokens JWT e cookie do refresh token."""

from django.conf import settings
from django.core.exceptions import PermissionDenied
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken


def issue_tokens(user):
    """Retorna (access, refresh) para o usuário."""
    refresh = RefreshToken.for_user(user)
    return str(refresh.access_token), str(refresh)


def revoke_refresh(raw_token):
    """Invalida o refresh token (blacklist). Tokens inválidos são ignorados."""
    if not raw_token:
        return
    try:
        RefreshToken(raw_token).blacklist()
    except TokenError:
        pass


def set_refresh_cookie(response, raw_token):
    options = settings.JWT_REFRESH_COOKIE
    response.set_cookie(
        options["key"],
        raw_token,
        max_age=int(settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"].total_seconds()),
        path=options["path"],
        domain=options["domain"],
        secure=options["secure"],
        httponly=options["httponly"],
        samesite=options["samesite"],
    )


def clear_refresh_cookie(response):
    options = settings.JWT_REFRESH_COOKIE
    response.delete_cookie(options["key"], path=options["path"], domain=options["domain"], samesite=options["samesite"])


PLATFORM_HEADER = "X-Client-Platform"


def is_native_client(request):
    """
    App Android/iOS (Capacitor). Nele o refresh token trafega no corpo e é guardado no
    Keychain/Keystore do aparelho, pois cookies entre o app e a API não são confiáveis
    (especialmente no iOS). No navegador, o refresh fica em cookie HttpOnly.
    """
    return request.headers.get(PLATFORM_HEADER, "").lower() == "native"


def get_refresh_cookie(request):
    return request.COOKIES.get(settings.JWT_REFRESH_COOKIE["key"], "")


def get_refresh_token(request, check_origin=True):
    """Refresh token da requisição: corpo (app nativo) ou cookie (navegador, com checagem de origem)."""
    if is_native_client(request):
        token = request.data.get("refresh", "") if hasattr(request, "data") else ""
        return token if isinstance(token, str) else ""
    if check_origin:
        ensure_trusted_origin(request)
    return get_refresh_cookie(request)


def ensure_trusted_origin(request):
    """
    Proteção contra CSRF nas rotas autenticadas por cookie (refresh e logout).

    Além do SameSite do cookie, recusa requisições cuja origem não seja o próprio
    backend nem um frontend autorizado em CORS_ALLOWED_ORIGINS.
    """
    origin = request.headers.get("Origin")
    if not origin:
        return
    own_origin = f"{request.scheme}://{request.get_host()}"
    if origin != own_origin and origin not in settings.CORS_ALLOWED_ORIGINS:
        raise PermissionDenied("Origem não autorizada.")
