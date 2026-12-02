"""Remove ofertas antigas de fornecedores cujos termos limitam por quanto tempo o conteúdo pode ser mantido."""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.search.models import Offer
from apps.search.providers.registry import get_all_providers


class Command(BaseCommand):
    help = (
        "Apaga ofertas além do prazo de retenção do fornecedor (ex.: Google Places, 30 dias). Ofertas usadas "
        "em roteiros ou favoritas são mantidas, mas perdem foto e coordenadas, que o fornecedor não permite guardar."
    )

    def handle(self, *args, **options):
        for provider in get_all_providers():
            if not provider.retention_days:
                continue
            old = Offer.objects.filter(
                provider=provider.name, retrieved_at__lt=timezone.now() - timedelta(days=provider.retention_days)
            )
            kept = old.filter(itinerary_items__isnull=False) | old.filter(favorites__isnull=False)
            removed, _ = old.exclude(pk__in=kept.values("pk")).delete()
            scrubbed = 0
            for offer in kept.distinct():
                offer.latitude = offer.longitude = None
                offer.image_url = ""
                offer.extra = {k: v for k, v in offer.extra.items() if k != "photos" and not k.startswith(("photo_", "image_"))}
                offer.save(update_fields=["latitude", "longitude", "image_url", "extra"])
                scrubbed += 1
            self.stdout.write(f"{provider.name}: {removed} removidas, {scrubbed} anonimizadas")
