"""
Utilitários dos provedores de DEMONSTRAÇÃO.

Os provedores de demonstração geram dados fictícios e determinísticos para a
mesma consulta, só para testar o fluxo enquanto nenhuma fonte real está
configurada. Todos usam data_kind=DEMO, não têm link de compra e são exibidos
como demonstrativos. Nunca devem ser apresentados como dados reais.
"""

import hashlib
import random
from datetime import datetime, time
from decimal import Decimal

from django.utils import timezone

from ..models import Offer

DEMO = Offer.DataKind.DEMO
DEMO_NOTE = "Valor fictício de demonstração"


def seeded_random(*parts):
    seed = hashlib.sha256("|".join(str(p).lower() for p in parts).encode()).hexdigest()
    return random.Random(int(seed[:16], 16))


def demo_money(rng, low, high):
    return Decimal(rng.randint(low, high)) + Decimal("0.90")


def demo_rating(rng):
    return Decimal(rng.randint(35, 49)) / Decimal(10)


def aware(day, hour, minute):
    return timezone.make_aware(datetime.combine(day, time(hour, minute)))
