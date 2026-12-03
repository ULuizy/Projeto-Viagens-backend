"""Utilitários compartilhados pelos testes dos apps."""

from datetime import date
from decimal import Decimal

from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.accounts.models import User
from apps.search.providers.registry import clear_cache
from apps.trips.models import Trip

PASSWORD = "S3nha-forte!"

DEMO_PROVIDERS = [
    "apps.search.providers.flights.demo.DemoFlightProvider",
    "apps.search.providers.buses.demo.DemoBusProvider",
    "apps.search.providers.accommodations.demo.DemoAccommodationProvider",
    "apps.search.providers.restaurants.demo.DemoRestaurantProvider",
    "apps.search.providers.attractions.demo.DemoAttractionProvider",
]


def make_user(username="ana"):
    return User.objects.create_user(username, f"{username}@example.com", PASSWORD)


def make_trip(user, **kwargs):
    data = dict(
        origin="São Paulo",
        destination="Rio de Janeiro",
        start_date=date(2027, 1, 10),
        end_date=date(2027, 1, 13),
        travelers=2,
        budget=Decimal("6000.00"),
    )
    data.update(kwargs)
    return Trip.objects.create(user=user, **data)


@override_settings(SEARCH_PROVIDERS=DEMO_PROVIDERS, SEARCH_PROVIDER_BACKOFF_SECONDS=0, SEARCH_ON_DEMAND_CATEGORIES=[])
class APITestBase(APITestCase):
    """Limpa cache (throttling e pesquisas) e provedores carregados entre testes."""

    def setUp(self):
        super().setUp()
        cache.clear()
        clear_cache()
        self.addCleanup(clear_cache)

    def login(self, user):
        self.client.force_authenticate(user)
        return user

    def run_search(self, trip, categories=None):
        """Executa a pesquisa como a API faria (tarefa Celery em modo síncrono)."""
        from apps.search.services.search_jobs import start_search

        with self.captureOnCommitCallbacks(execute=True):
            job = start_search(trip, categories)
        job.refresh_from_db()
        return job
