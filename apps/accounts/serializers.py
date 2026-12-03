from django.contrib.auth import authenticate, password_validation
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from . import avatars
from .models import User


class UserSerializer(serializers.ModelSerializer):
    avatar = serializers.SerializerMethodField(
        help_text="Foto de perfil em 3 tamanhos ({'96': url, '256': url, '512': url}) ou null. As URLs são imutáveis (hash no nome)."
    )

    has_password = serializers.SerializerMethodField(help_text="Falso nas contas criadas pelo Google.")
    google_email = serializers.SerializerMethodField(help_text="E-mail da conta Google conectada, ou null.")

    email_verified = serializers.SerializerMethodField()

    plan = serializers.SerializerMethodField(help_text="Plano em vigor.")

    class Meta:
        model = User
        fields = ("id", "username", "email", "date_joined", "avatar", "has_password", "google_email", "email_verified", "plan")
        read_only_fields = ("id", "username", "email", "date_joined")

    @extend_schema_field(serializers.ChoiceField(choices=User.Plan.choices))
    def get_plan(self, user):
        return user.active_plan

    def get_email_verified(self, user) -> bool:
        return user.email_verified_at is not None

    def get_has_password(self, user) -> bool:
        return user.has_usable_password()

    @extend_schema_field(serializers.EmailField(allow_null=True))
    def get_google_email(self, user):
        return user.social_accounts.filter(provider="google").values_list("email", flat=True).first()

    @extend_schema_field(serializers.DictField(child=serializers.CharField(), allow_null=True))
    def get_avatar(self, user):
        return avatars.urls(user, self.context.get("request"))


class AvatarUploadSerializer(serializers.Serializer):
    file = serializers.FileField(help_text="Foto JPEG, PNG ou WebP de até 5 MB (até 25 megapixels).")

    def validate_file(self, upload):
        if upload.size > avatars.MAX_UPLOAD_BYTES:
            raise serializers.ValidationError("A foto é grande demais. O limite é de 5 MB.")
        return upload


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, style={"input_type": "password"})

    class Meta:
        model = User
        fields = ("username", "email", "password")
        extra_kwargs = {"email": {"required": True}}

    def validate_email(self, value):
        value = value.strip().lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("Já existe uma conta com este e-mail.")
        return value

    def validate(self, attrs):
        user = User(username=attrs.get("username"), email=attrs.get("email"))
        password_validation.validate_password(attrs["password"], user)
        return attrs

    def create(self, validated_data):
        return User.objects.create_user(**validated_data)


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField(write_only=True, style={"input_type": "password"})

    def validate(self, attrs):
        user = authenticate(self.context.get("request"), username=attrs["username"], password=attrs["password"])
        if user is None:
            raise serializers.ValidationError("Usuário ou senha inválidos.")
        attrs["user"] = user
        return attrs


class ForgotPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField()


class ResetPasswordSerializer(serializers.Serializer):
    uid = serializers.CharField(max_length=64)
    token = serializers.CharField(max_length=128)
    password = serializers.CharField(max_length=128, write_only=True, style={"input_type": "password"})


class VerifyEmailSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=512)


class MessageSerializer(serializers.Serializer):
    message = serializers.CharField()


class AuthResponseSerializer(serializers.Serializer):
    """
    Resposta de login, cadastro e renovação.

    No navegador, o refresh token vai em cookie HttpOnly. No app nativo
    (header X-Client-Platform: native), vem em `refresh`.
    """

    access = serializers.CharField()
    refresh = serializers.CharField(required=False, help_text="Somente para o app nativo.")
    user = UserSerializer()


class RefreshRequestSerializer(serializers.Serializer):
    refresh = serializers.CharField(required=False, help_text="Somente no app nativo; no navegador usa o cookie.")


class NonceSerializer(serializers.Serializer):
    nonce = serializers.CharField(help_text="Uso único, válido por 10 minutos; vai dentro do ID token pedido ao Google.")


class GoogleCredentialSerializer(serializers.Serializer):
    credential = serializers.CharField(max_length=4096, write_only=True, help_text="ID token emitido pelo Google.")
    nonce = serializers.CharField(max_length=128, write_only=True)


class GoogleConnectSerializer(GoogleCredentialSerializer):
    password = serializers.CharField(write_only=True, style={"input_type": "password"})


class PasswordConfirmSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
