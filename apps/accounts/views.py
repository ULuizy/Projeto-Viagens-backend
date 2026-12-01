from django.contrib.auth import get_user_model
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import permissions, serializers, status
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from . import avatars, services
from .serializers import (
    AuthResponseSerializer,
    AvatarUploadSerializer,
    LoginSerializer,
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
    if services.is_native_client(request):
        data["refresh"] = refresh
        return Response(data, status=status_code)
    response = Response(data, status=status_code)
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
