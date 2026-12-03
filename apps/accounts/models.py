from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


class User(AbstractUser):
    """Usuário da plataforma. Modelo próprio para permitir evolução (ex.: plano premium)."""

    # Hash do conteúdo da foto de perfil (vazio = sem foto). Os arquivos ficam no storage: veja avatars.py.
    avatar_hash = models.CharField(max_length=32, blank=True, default="", editable=False)
    email_verified_at = models.DateTimeField("e-mail confirmado em", null=True, blank=True, editable=False)

    class Plan(models.TextChoices):
        FREE = "free", "Gratuito"
        PASS = "pass", "Passe Viagem"
        AGENCY = "agency", "Agência"

    class PlanSource(models.TextChoices):
        ADMIN = "admin", "Definido no admin"
        STRIPE = "stripe", "Pago pelo Stripe"

    # Quem paga pelo Stripe tem o plano controlado pelos eventos dele; o admin pode conceder à mão.
    plan = models.CharField("plano", max_length=10, choices=Plan.choices, default=Plan.FREE)
    plan_source = models.CharField("origem do plano", max_length=10, choices=PlanSource.choices, default=PlanSource.ADMIN, editable=False)
    plan_started_at = models.DateTimeField("plano desde", null=True, blank=True, help_text="Em branco: agora.")
    plan_expires_at = models.DateTimeField(
        "plano válido até", null=True, blank=True, help_text="Em branco: o Passe vence sozinho; a Agência não vence.",
    )

    @property
    def active_plan(self):
        """Plano em vigor: vencido volta a ser o gratuito."""
        expired = self.plan_expires_at is not None and self.plan_expires_at <= timezone.now()
        return self.Plan.FREE if expired else self.Plan(self.plan)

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
