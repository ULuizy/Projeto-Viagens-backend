from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Usuário da plataforma. Modelo próprio para permitir evolução (ex.: plano premium)."""

    # Hash do conteúdo da foto de perfil (vazio = sem foto). Os arquivos ficam no storage: veja avatars.py.
    avatar_hash = models.CharField(max_length=32, blank=True, default="", editable=False)

    class Meta:
        verbose_name = "usuário"
        verbose_name_plural = "usuários"
