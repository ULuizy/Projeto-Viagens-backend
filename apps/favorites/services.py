from django.core.exceptions import ValidationError

from .models import Favorite


def add_favorite(user, offer):
    """Salva a oferta nos favoritos (idempotente). Retorna (favorito, criado)."""
    if offer.trip.user_id != user.pk:
        raise ValidationError({"offer": "Oferta não encontrada."})
    return Favorite.objects.get_or_create(user=user, offer=offer)


def remove_favorite(user, offer_id):
    """Remove dos favoritos. Retorna se havia algo a remover."""
    deleted, _ = Favorite.objects.filter(user=user, offer_id=offer_id).delete()
    return deleted > 0
