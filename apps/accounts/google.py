"""
Login com o Google (OpenID Connect), validado inteiramente no servidor.

O navegador (Google Identity Services) ou o app (SDK nativo) entrega um ID token; nada nele é confiável antes de:
1. assinatura RS256 conferida com as chaves públicas do Google;
2. `aud` igual a um dos nossos client IDs, `iss` do Google e dentro da validade;
3. `nonce` igual ao que este servidor emitiu, aceito uma única vez (token roubado ou repetido não serve);
4. e-mail verificado.

A pessoa é identificada pelo `sub` (estável e nunca reutilizado), jamais pelo e-mail. Uma conta que já existe só é
conectada ao Google por quem está logado nela e confirma a senha: o cadastro por senha não verifica o e-mail, então
juntar contas pelo e-mail permitiria que alguém as criasse antes e ficasse com acesso. Não guardamos tokens do Google.
"""

import hmac
import logging
import re
import secrets

import jwt
from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from rest_framework.exceptions import APIException, ValidationError

from apps.search.providers.base import ProviderError
from apps.search.services import http

from .emails import mark_verified
from .models import SocialAccount, User

logger = logging.getLogger(__name__)

PROVIDER = "google"
JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ["https://accounts.google.com", "accounts.google.com"]
KEYS_CACHE = "google-signin:keys"
KEYS_SECONDS = 3600
NONCE_SECONDS = 600
MAX_TOKEN_LENGTH = 4096


class GoogleUnavailable(APIException):
    status_code = 503
    default_code = "google_unavailable"
    default_detail = "O login com o Google não está disponível agora."


class GoogleRejected(APIException):
    status_code = 400  # não usar 401: o frontend o trataria como sessão expirada
    default_code = "google_invalid"
    default_detail = "Não foi possível confirmar sua conta Google. Tente novamente."


class AccountConflict(APIException):
    status_code = 409
    default_code = "account_exists"
    default_detail = "Já existe uma conta com este e-mail. Entre com sua senha e conecte o Google em Perfil."


def ensure_enabled():
    if not settings.GOOGLE_OAUTH_CLIENT_IDS:
        raise GoogleUnavailable()


def _nonce_key(nonce):
    return f"google-signin:nonce:{nonce}"


def issue_nonce():
    ensure_enabled()
    nonce = secrets.token_urlsafe(32)
    cache.set(_nonce_key(nonce), 1, timeout=NONCE_SECONDS)
    return nonce


def _fetch_keys():
    try:
        data = http.request_json("google_signin", "certs", "GET", JWKS_URL, timeout=8)
        keys = {key["kid"]: key for key in data["keys"]}
    except (ProviderError, KeyError, TypeError):
        raise GoogleUnavailable() from None
    cache.set(KEYS_CACHE, keys, timeout=KEYS_SECONDS)
    return keys


def _signing_key(kid):
    keys = cache.get(KEYS_CACHE) or _fetch_keys()
    # Chave desconhecida pode ser rotação do Google; busca de novo no máximo uma vez por minuto.
    if kid not in keys and cache.add(f"{KEYS_CACHE}:refetch", 1, timeout=60):
        keys = _fetch_keys()
    if kid not in keys:
        raise GoogleRejected()
    return jwt.PyJWK(keys[kid], algorithm="RS256").key


@sensitive_variables()
def verify(credential, nonce):
    """Valida o ID token e consome o nonce. Devolve só o que usamos: {subject, email}."""
    ensure_enabled()
    if len(credential) > MAX_TOKEN_LENGTH:
        raise GoogleRejected()
    try:
        kid = jwt.get_unverified_header(credential).get("kid")
        claims = jwt.decode(
            credential, _signing_key(kid), algorithms=["RS256"], audience=settings.GOOGLE_OAUTH_CLIENT_IDS,
            issuer=ISSUERS, leeway=10, options={"require": ["exp", "iat", "aud", "iss", "sub"]},
        )
    except (jwt.PyJWTError, TypeError, ValueError):
        logger.warning("Login com Google recusado: token inválido")
        raise GoogleRejected() from None
    if not hmac.compare_digest(str(claims.get("nonce", "")).encode(), nonce.encode()):
        logger.warning("Login com Google recusado: nonce diferente")
        raise GoogleRejected()
    if not cache.delete(_nonce_key(nonce)):  # expirado ou já usado
        logger.warning("Login com Google recusado: nonce expirado ou repetido")
        raise GoogleRejected()
    email = str(claims.get("email", "")).strip().lower()
    if not email or str(claims.get("email_verified", "")).lower() != "true":
        raise GoogleRejected("Confirme o e-mail da sua conta Google antes de usá-la aqui.")
    return {"subject": str(claims["sub"]), "email": email}


def _username(email):
    base = re.sub(r"[^a-z0-9._-]", "", email.split("@")[0].lower())[:30] or "viajante"
    name = base
    while User.objects.filter(username__iexact=name).exists():
        name = f"{base}-{secrets.token_hex(3)}"
    return name


def sign_in(identity):
    """Devolve (usuário, criado). Entra na conta já ligada a este Google ou cria uma nova, sem senha."""
    link = SocialAccount.objects.select_related("user").filter(provider=PROVIDER, subject=identity["subject"]).first()
    if link:
        if not link.user.is_active:
            raise GoogleRejected("Esta conta está desativada.")
        SocialAccount.objects.filter(pk=link.pk).update(email=identity["email"], last_login_at=timezone.now())
        if link.user.email.lower() == identity["email"]:
            mark_verified(link.user)
        return link.user, False
    if User.objects.filter(email__iexact=identity["email"]).exists():
        raise AccountConflict()
    try:
        with transaction.atomic():
            user = User.objects.create_user(_username(identity["email"]), identity["email"], password=None)
            mark_verified(user)  # o Google só chega aqui com e-mail verificado
            SocialAccount.objects.create(user=user, provider=PROVIDER, last_login_at=timezone.now(), **identity)
    except IntegrityError:  # dois pedidos simultâneos
        raise GoogleRejected() from None
    return user, True


def require_password(user, password):
    """Confirmação de identidade antes de mudar as formas de entrar na conta."""
    if not user.has_usable_password() or not user.check_password(password):
        raise ValidationError({"password": ["Senha incorreta."]})


def connect(user, identity):
    if SocialAccount.objects.filter(provider=PROVIDER, subject=identity["subject"]).exclude(user=user).exists():
        raise AccountConflict("Esta conta Google já está conectada a outro usuário.", code="google_in_use")
    if user.social_accounts.filter(provider=PROVIDER).exclude(subject=identity["subject"]).exists():
        raise AccountConflict("Desconecte a conta Google atual antes de conectar outra.", code="google_already_connected")
    SocialAccount.objects.get_or_create(user=user, provider=PROVIDER, subject=identity["subject"], defaults={"email": identity["email"]})
    if user.email.lower() == identity["email"]:
        mark_verified(user)
    logger.info("Google conectado ao usuário %s", user.pk)


def disconnect(user, password):
    if not user.has_usable_password():
        raise ValidationError({"non_field_errors": ["Esta conta só entra pelo Google; desconectar deixaria você sem acesso."]})
    require_password(user, password)
    user.social_accounts.filter(provider=PROVIDER).delete()
    logger.info("Google desconectado do usuário %s", user.pk)
