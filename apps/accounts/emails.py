"""
Recuperação de senha e confirmação de e-mail.

Os links levam o código depois de `#`: o navegador não o envia ao servidor do site nem no Referer. O envio roda em
tarefa Celery, para a resposta não revelar (nem pelo tempo) se o e-mail tem conta.
"""

from django.conf import settings
from django.contrib.auth import password_validation
from django.contrib.auth.tokens import default_token_generator
from django.core import signing
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.views.decorators.debug import sensitive_variables
from rest_framework.exceptions import APIException, ValidationError
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from .models import User

SALT = "email-verify"
VERIFY_SECONDS = 3 * 24 * 3600


class EmailUnavailable(APIException):
    status_code = 503
    default_code = "email_unavailable"
    default_detail = "O envio de e-mails não está disponível agora."


class InvalidLink(APIException):
    status_code = 400
    default_code = "invalid_link"
    default_detail = "Este link é inválido ou venceu. Peça um novo."


def ensure_enabled():
    if not settings.EMAIL_ENABLED:
        raise EmailUnavailable


@sensitive_variables()
def send_password_reset(user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    link = f"{settings.FRONTEND_URL}/redefinir-senha#uid={uid}&token={default_token_generator.make_token(user)}"
    send_mail(
        "TripRoteiro: criar nova senha",
        f"Olá, {user.username}.\n\nPara criar uma nova senha, abra o link (vale por 1 hora):\n{link}\n\n"
        "Se você não pediu isso, ignore esta mensagem: sua senha continua a mesma.",
        None, [user.email],
    )


@sensitive_variables()
def send_verification(user):
    token = signing.dumps([user.pk, user.email], salt=SALT)
    link = f"{settings.FRONTEND_URL}/confirmar-email#token={token}"
    send_mail(
        "TripRoteiro: confirme seu e-mail",
        f"Olá, {user.username}.\n\nConfirme seu e-mail abrindo o link (vale por 3 dias):\n{link}\n\n"
        "Se você não criou uma conta no TripRoteiro, ignore esta mensagem.",
        None, [user.email],
    )


def mark_verified(user):
    if user.email_verified_at is None:
        user.email_verified_at = timezone.now()
        user.save(update_fields=["email_verified_at"])


def verify_email(token):
    try:
        pk, email = signing.loads(token, salt=SALT, max_age=VERIFY_SECONDS)
        user = User.objects.get(pk=pk, email=email, is_active=True)
    except (signing.BadSignature, ValueError, TypeError, User.DoesNotExist):
        raise InvalidLink from None
    mark_verified(user)


@sensitive_variables()
@transaction.atomic
def reset_password(uid, token, password):
    """Troca a senha, encerra todas as sessões e confirma o e-mail (quem abriu o link controla a caixa)."""
    try:
        user = User.objects.select_for_update().get(pk=force_str(urlsafe_base64_decode(uid)), is_active=True)
    except (ValueError, TypeError, OverflowError, User.DoesNotExist):
        raise InvalidLink from None
    if not default_token_generator.check_token(user, token):
        raise InvalidLink
    try:
        password_validation.validate_password(password, user)
    except DjangoValidationError as exc:
        raise ValidationError({"password": exc.messages}) from None
    user.set_password(password)
    user.email_verified_at = user.email_verified_at or timezone.now()
    user.save(update_fields=["password", "email_verified_at"])
    BlacklistedToken.objects.bulk_create(
        [BlacklistedToken(token=t) for t in OutstandingToken.objects.filter(user=user, blacklistedtoken__isnull=True)]
    )
