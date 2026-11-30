from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """Usuário da plataforma. Modelo próprio para permitir evolução (ex.: plano premium)."""

    class Meta:
        verbose_name = "usuário"
        verbose_name_plural = "usuários"
