from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Usuário da plataforma. Modelo próprio para permitir evolução (ex.: plano premium)."""

    # Hash do conteúdo da foto de perfil (vazio = sem foto). Os arquivos ficam no storage: veja avatars.py.
    avatar_hash = models.CharField(max_length=32, blank=True, default="", editable=False)

    class Meta:
        verbose_name = "usuário"
        verbose_name_plural = "usuários"


class SocialAccount(models.Model):
    """Conta externa (Google) que pode entrar como este usuário. Guardamos só o identificador e o e-mail, nunca tokens."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="social_accounts")
    provider = models.CharField("provedor", max_length=20)
    subject = models.CharField("identificador no provedor", max_length=255)
    email = models.EmailField("e-mail no provedor")
    created_at = models.DateTimeField("conectada em", auto_now_add=True)
    last_login_at = models.DateTimeField("último login", null=True, blank=True)

    class Meta:
        verbose_name = "conta conectada"
        verbose_name_plural = "contas conectadas"
        constraints = [
            models.UniqueConstraint(fields=["provider", "subject"], name="unique_social_subject"),
            models.UniqueConstraint(fields=["user", "provider"], name="unique_social_provider_per_user"),
        ]

    def __str__(self):
        return f"{self.provider}: usuário {self.user_id}"
