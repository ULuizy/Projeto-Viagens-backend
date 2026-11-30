from django.conf import settings
from django.db import models


class Favorite(models.Model):
    """Oferta salva pelo usuário. Ofertas favoritadas não são apagadas por novas pesquisas."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="favorites")
    offer = models.ForeignKey("search.Offer", on_delete=models.CASCADE, related_name="favorites")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "offer"], name="unique_favorite_per_user")]
        verbose_name = "favorito"
        verbose_name_plural = "favoritos"

    def __str__(self):
        return f"{self.user} ♥ {self.offer}"
