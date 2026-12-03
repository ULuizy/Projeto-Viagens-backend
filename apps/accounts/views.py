from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import update_last_login
from django.db import transaction
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import permissions, serializers, status
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.billing import services as billing

from . import avatars, emails, google, services, tasks
from .serializers import (
    AuthResponseSerializer,
    AvatarUploadSerializer,
    ForgotPasswordSerializer,
    MessageSerializer,
    ResetPasswordSerializer,
    VerifyEmailSerializer,
    GoogleConnectSerializer,
    GoogleCredentialSerializer,
    LoginSerializer,
    NonceSerializer,
    PasswordConfirmSerializer,
    RefreshRequestSerializer,
    RegisterSerializer,
    UserSerializer,
)

User = get_user_model()

PLATFORM_HEADER = OpenApiParameter(
    name=services.PLATFORM_HEADER,
    location=OpenApiParameter.HEADER,
    required=False,
    enum=["native"],
    description=(
        "Envie `native` no app Android/iOS: o refresh token vem no corpo (para o Keychain/Keystore) "
        "em vez de cookie. No navegador, omita (refresh em cookie HttpOnly)."
    ),
)


def _auth_response(request, user, access, refresh, status_code=status.HTTP_200_OK):
    data = {"access": access, "user": UserSerializer(user).data}
    native = services.is_native_client(request)
    if native:
        data["refresh"] = refresh
    response = Response(data, status=status_code)
    response["Cache-Control"] = "no-store"  # nenhum navegador ou proxy pode guardar uma resposta com token
    if not native:
        services.set_refresh_cookie(response, refresh)
    return response


def _session_expired():
    response = Response(
        {"code": "session_expired", "message": "Sessão expirada. Entre novamente.", "fields": {}},
        status=status.HTTP_401_UNAUTHORIZED,
    )
    services.clear_refresh_cookie(response)
    return response


class AuthThrottleMixin:
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"


@extend_schema(tags=["auth"], parameters=[PLATFORM_HEADER])
class RegisterView(AuthThrottleMixin, APIView):
    @extend_schema(request=RegisterSerializer, responses={201: AuthResponseSerializer})
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        if settings.EMAIL_ENABLED:  # falha no envio não impede o cadastro: dá para reenviar em Perfil
            transaction.on_commit(lambda: tasks.verification_email.delay(user.pk), robust=True)
        return _auth_response(request, user, *services.issue_tokens(user), status_code=status.HTTP_201_CREATED)


@extend_schema(tags=["auth"], parameters=[PLATFORM_HEADER])
class LoginView(AuthThrottleMixin, APIView):
    @extend_schema(request=LoginSerializer, responses={200: AuthResponseSerializer})
    def post(self, request):
        serializer = LoginSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        return _auth_response(request, user, *services.issue_tokens(user))


@extend_schema(tags=["auth"], parameters=[PLATFORM_HEADER])
class RefreshView(AuthThrottleMixin, APIView):
    """Renova o access token (com rotação): cookie no navegador, corpo no app nativo."""

    # Limite próprio: a renovação ocorre a cada abertura do app e não pode disputar
    # o limite do login, que é baixo para frear tentativas de senha.
    throttle_scope = "auth_refresh"

    @extend_schema(
        request=RefreshRequestSerializer,
        responses={200: AuthResponseSerializer, 401: OpenApiResponse(description="Sessão expirada")},
    )
    def post(self, request):
        try:
            old = RefreshToken(services.get_refresh_token(request))
            user = User.objects.get(pk=old["user_id"], is_active=True)
            old.blacklist()
        except (TokenError, User.DoesNotExist, KeyError):
            return _session_expired()
        return _auth_response(request, user, *services.issue_tokens(user))


@extend_schema(tags=["auth"], parameters=[PLATFORM_HEADER])
class LogoutView(AuthThrottleMixin, APIView):
    @extend_schema(request=RefreshRequestSerializer, responses={204: None})
    def post(self, request):
        services.revoke_refresh(services.get_refresh_token(request))
        response = Response(status=status.HTTP_204_NO_CONTENT)
        services.clear_refresh_cookie(response)
        return response


@extend_schema(tags=["auth"])
class ForgotPasswordView(AuthThrottleMixin, APIView):
    throttle_scope = "email"

    @extend_schema(request=ForgotPasswordSerializer, responses={200: MessageSerializer, 503: None})
    def post(self, request):
        emails.ensure_enabled()
        payload = ForgotPasswordSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        tasks.password_reset_email.delay(payload.validated_data["email"].strip().lower())
        return Response({"message": "Se existir uma conta com este e-mail, enviamos um link para criar uma nova senha."})


@extend_schema(tags=["auth"])
class ResetPasswordView(AuthThrottleMixin, APIView):
    @extend_schema(request=ResetPasswordSerializer, responses={204: None, 400: None})
    def post(self, request):
        payload = ResetPasswordSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        emails.reset_password(**payload.validated_data)
        response = Response(status=status.HTTP_204_NO_CONTENT)
        services.clear_refresh_cookie(response)
        return response


@extend_schema(tags=["auth"])
class VerifyEmailView(AuthThrottleMixin, APIView):
    @extend_schema(request=VerifyEmailSerializer, responses={204: None, 400: None})
    def post(self, request):
        payload = VerifyEmailSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        emails.verify_email(payload.validated_data["token"])
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=["auth"])
class ResendVerificationView(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "email"

    @extend_schema(request=None, responses={204: None, 503: None})
    def post(self, request):
        emails.ensure_enabled()
        tasks.verification_email.delay(request.user.pk)
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=["auth"])
class MeView(APIView):
    @extend_schema(responses=UserSerializer)
    def get(self, request):
        return Response(UserSerializer(request.user, context={"request": request}).data)

    @extend_schema(
        responses={204: None},
        parameters=[PLATFORM_HEADER],
        description="Exclui a conta e todos os dados do usuário (LGPD; exigido pelas lojas de apps).",
    )
    def delete(self, request):
        billing.cancel_everything(request.user)  # falhou no Stripe: a conta fica, para ninguém seguir sendo cobrado
        services.revoke_refresh(services.get_refresh_token(request, check_origin=False))
        request.user.delete()
        response = Response(status=status.HTTP_204_NO_CONTENT)
        services.clear_refresh_cookie(response)
        return response


@extend_schema(tags=["auth"])
class AvatarView(APIView):
    """Foto de perfil do próprio usuário (sempre a do usuário autenticado: não há id na rota)."""

    parser_classes = [MultiPartParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "avatar"

    @extend_schema(
        summary="Enviar foto de perfil",
        request={"multipart/form-data": AvatarUploadSerializer},
        responses={200: UserSerializer},
        description=(
            "Reencoda a imagem em WebP quadrado (96/256/512 px), remove metadados (EXIF/GPS) e substitui a foto anterior. "
            "Aceita JPEG, PNG e WebP de até 5 MB."
        ),
    )
    def post(self, request):
        payload = AvatarUploadSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        try:
            avatars.save(request.user, payload.validated_data["file"])
        except avatars.AvatarError as exc:
            raise serializers.ValidationError({"file": [str(exc)]}) from None
        return Response(UserSerializer(request.user, context={"request": request}).data)

    put = post

    @extend_schema(summary="Remover foto de perfil", responses={200: UserSerializer})
    def delete(self, request):
        avatars.remove(request.user)
        return Response(UserSerializer(request.user, context={"request": request}).data)


def _google_identity(request, serializer_class):
    """Valida o corpo, confere o vínculo do nonce com o navegador e o ID token."""
    payload = serializer_class(data=request.data)
    payload.is_valid(raise_exception=True)
    data = payload.validated_data
    if "password" in data:  # senha primeiro: erro de digitação não gasta o nonce
        google.require_password(request.user, data["password"])
    if not services.nonce_matches_browser(request, data["nonce"]):
        raise google.GoogleRejected()
    return google.verify(data["credential"], data["nonce"])


@extend_schema(tags=["auth"], parameters=[PLATFORM_HEADER])
class GoogleNonceView(AuthThrottleMixin, APIView):
    throttle_scope = "auth_nonce"

    @extend_schema(request=None, responses={200: NonceSerializer, 503: OpenApiResponse(description="Login com Google desligado")})
    def post(self, request):
        nonce = google.issue_nonce()
        response = Response({"nonce": nonce})
        response["Cache-Control"] = "no-store"
        if not services.is_native_client(request):
            services.set_nonce_cookie(response, nonce, google.NONCE_SECONDS)
        return response


@extend_schema(tags=["auth"], parameters=[PLATFORM_HEADER])
class GoogleLoginView(AuthThrottleMixin, APIView):
    @extend_schema(
        request=GoogleCredentialSerializer,
        responses={200: AuthResponseSerializer, 201: AuthResponseSerializer,
                   400: OpenApiResponse(description="Token recusado"), 409: OpenApiResponse(description="`account_exists`")},
        description="Entra (200) ou cria a conta (201) com um ID token do Google. Peça antes um nonce em `/auth/google/nonce/`.",
    )
    def post(self, request):
        user, created = google.sign_in(_google_identity(request, GoogleCredentialSerializer))
        update_last_login(None, user)
        code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return _auth_response(request, user, *services.issue_tokens(user), status_code=code)


@extend_schema(tags=["auth"])
class GoogleConnectView(APIView):
    """Conecta o Google à conta logada; exige a senha."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    @extend_schema(request=GoogleConnectSerializer, responses={200: UserSerializer}, parameters=[PLATFORM_HEADER])
    def post(self, request):
        google.connect(request.user, _google_identity(request, GoogleConnectSerializer))
        return Response(UserSerializer(request.user, context={"request": request}).data)


@extend_schema(tags=["auth"])
class GoogleDisconnectView(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    @extend_schema(request=PasswordConfirmSerializer, responses={200: UserSerializer})
    def post(self, request):
        payload = PasswordConfirmSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        google.disconnect(request.user, payload.validated_data["password"])
        return Response(UserSerializer(request.user, context={"request": request}).data)
