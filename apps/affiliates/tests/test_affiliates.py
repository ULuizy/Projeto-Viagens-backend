"""Afiliados: só links oficiais cadastrados e sem alteração, cliques registrados, nada de dados de outro site."""

from datetime import date
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.affiliates import services
from apps.affiliates.models import AffiliateClick, AffiliateLink
from apps.affiliates.partners import get_partner
from apps.affiliates.partners.base import BuiltLink
from apps.search.models import Offer
from common.testing import APITestBase, make_trip, make_user

class AffiliateTestBase(APITestBase):
    def setUp(self):
        super().setUp()
        self.user = make_user()
        self.trip = make_trip(self.user, destination="Salvador (BA)", travelers=2,
                              start_date=date(2027, 1, 10), end_date=date(2027, 1, 13))

    def hotel(self, **extra):
        return Offer.objects.create(
            trip=self.trip, category="accommodation", kind="hotel", data_kind="real", provider="serpapi_hotels",
            provider_label="Google Hotels (SerpApi)", title="Hotel & Mar <Bahia>", price=Decimal("300"),
            price_unit="per_night", retrieved_at=timezone.now(), extra=extra,
        )


OFFICIAL = (
    "https://www.hotels.com/affiliate?landingPage=https%3A%2F%2Fwww.hoteis.com%2FHotel-Search%3Fdestination%3DSalvador"
    "%252C%2BBahia%26startDate%3D2026-12-15%26endDate%3D2026-12-16%26adults%3D2&camref=C1&creativeref=R2&adref=A3"
)
GENERAL = "https://www.hotels.com/affiliate?landingPage=geral&camref=C1"


def register(url=OFFICIAL, destination="Salvador", **extra):
    AffiliateLink.objects.create(partner="hoteis_com", destination=destination, url=url, **extra)
    cache.clear()


@override_settings(AFFILIATE_PARTNERS=["hoteis_com"])
class RegisteredLinkTests(AffiliateTestBase):
    def url(self):
        return get_partner("hoteis_com").build_url(services.context_for(self.hotel()))

    def test_official_link_is_returned_byte_for_byte_and_never_exact(self):
        register()
        offer = self.hotel()
        built = get_partner("hoteis_com").build(services.context_for(offer), offer)
        self.assertEqual((built.url, built.exact), (OFFICIAL, False))

    def test_destination_link_wins_and_general_link_is_the_fallback(self):
        self.assertEqual(self.url(), "")  # nada cadastrado: sem botão
        register(GENERAL, destination="")
        register("https://www.hotels.com/affiliate?camref=PS", destination="Porto Seguro")
        self.assertEqual(self.url(), GENERAL)  # viagem para Salvador
        register()
        self.assertEqual(self.url(), OFFICIAL)

    def test_inactive_or_non_https_link_yields_no_button(self):
        register(active=False)
        self.assertEqual(self.url(), "")
        register("http://www.hotels.com/affiliate?camref=C1", destination="")
        self.assertEqual(services.booking_links(self.hotel()), [])

    def test_disabled_partner_is_unavailable(self):
        register()
        with override_settings(AFFILIATE_PARTNERS=[]):
            self.assertIsNone(get_partner("hoteis_com"))
            self.assertEqual(services.booking_links(self.hotel()), [])


@override_settings(AFFILIATE_PARTNERS=["hoteis_com"])
class BookingLinksTests(AffiliateTestBase):
    def setUp(self):
        super().setUp()
        register()

    def deals(self):
        return [
            {"source": "Booking.com", "rate_per_night": "280.00", "free_cancellation": True},
            {"source": "Hotels.com", "rate_per_night": "299.00", "free_cancellation": False},
        ]

    @override_settings(AFFILIATE_SHOW_PRICES=True)
    def test_registered_link_is_a_search_without_price_even_when_prices_are_on(self):
        link = services.booking_links(self.hotel(deals=self.deals()))[0]
        self.assertEqual((link["matches_property"], link["price_per_night"], link["listed_source"]),
                         (False, None, "Hotels.com"))

    def test_price_of_an_exact_link_is_the_partner_own_and_only_when_enabled(self):
        partner, offer = get_partner("hoteis_com"), self.hotel(deals=self.deals())
        with mock.patch.object(partner, "build", return_value=BuiltLink(OFFICIAL, exact=True)):
            self.assertIsNone(services.booking_links(offer)[0]["price_per_night"])
            with override_settings(AFFILIATE_SHOW_PRICES=True):
                self.assertEqual(services.booking_links(offer)[0]["price_per_night"], Decimal("299.00"))

    def test_booking_links_reach_the_api_without_exposing_the_partner_url(self):
        hotel = self.hotel(deals=self.deals())
        job = self.run_search(self.trip, ["accommodation"])
        hotel.search_job = job
        hotel.save()
        self.login(self.user)
        data = self.client.get(reverse("search-offers", args=[job.pk]), {"category": "accommodation"}).json()
        item = next(o for o in data["results"] if o["id"] == hotel.pk)
        link = item["booking_links"][0]
        self.assertTrue(link["url"].startswith("http://testserver/api/v1/go/"))
        self.assertIn("afiliado", link["disclosure"])
        self.assertIn("comissão", link["disclosure"])
        self.assertNotIn("hotels.com", link["url"])
        self.assertEqual([d["source"] for d in item["deals"]], ["Booking.com", "Hotels.com"])


@override_settings(AFFILIATE_PARTNERS=["hoteis_com"])
class GoRedirectTests(AffiliateTestBase):
    def setUp(self):
        super().setUp()
        register()

    def test_click_is_recorded_and_redirects_to_the_partner(self):
        offer = self.hotel()
        path = services.signed_path(offer, get_partner("hoteis_com"), self.user)
        response = self.client.get(path)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], OFFICIAL)  # nada de landingPage/camref/creativeref/adref alterado
        self.assertEqual(response["Cache-Control"], "no-store")
        click = AffiliateClick.objects.get()
        self.assertEqual((click.partner, click.offer_id, click.user_id, click.target_host),
                         ("hoteis_com", offer.pk, self.user.pk, "www.hotels.com"))

    def test_invalid_tampered_or_expired_tokens_are_404_and_not_counted(self):
        offer = self.hotel()
        token = services.signed_path(offer, get_partner("hoteis_com")).rstrip("/").rsplit("/", 1)[-1]
        self.assertEqual(self.client.get(reverse("affiliate-go", args=[token + "x"])).status_code, 404)
        self.assertEqual(self.client.get(reverse("affiliate-go", args=["lixo"])).status_code, 404)
        with mock.patch("apps.affiliates.services.settings.AFFILIATE_LINK_TTL", -1):
            self.assertEqual(self.client.get(reverse("affiliate-go", args=[token])).status_code, 404)
        self.assertEqual(AffiliateClick.objects.count(), 0)

    def test_disabled_partner_stops_redirecting(self):
        path = services.signed_path(self.hotel(), get_partner("hoteis_com"))
        with override_settings(AFFILIATE_PARTNERS=[]):
            self.assertEqual(self.client.get(path).status_code, 404)

    def test_non_accommodation_offer_is_404(self):
        offer = self.hotel()
        path = services.signed_path(offer, get_partner("hoteis_com"))
        offer.category = "restaurant"
        offer.save()
        self.assertEqual(self.client.get(path).status_code, 404)


@override_settings(AFFILIATE_PARTNERS=["hoteis_com"])
class MissingDestinationsTests(AffiliateTestBase):
    def test_searched_destinations_without_own_link_are_listed_for_staff(self):
        other = make_trip(self.user, destination="Ji-Paraná (RO)")
        for trip in (other, other, self.trip):
            self.run_search(trip, ["accommodation"])
        register(GENERAL, destination="")
        rows = services.destinations_without_link()
        self.assertEqual([(r["destination"], r["searches"]) for r in rows], [("Ji-Paraná (RO)", 2), ("Salvador (BA)", 1)])
        register(destination="Ji-Paraná")
        self.assertEqual([r["destination"] for r in services.destinations_without_link()], ["Salvador (BA)"])
        url = reverse("admin:affiliates_missing_destinations")
        self.assertEqual(self.client.get(url).status_code, 302)  # exige login de staff
        self.user.is_staff = self.user.is_superuser = True
        self.user.save()
        self.client.force_login(self.user)
        self.assertContains(self.client.get(url), "Salvador (BA)")
        self.assertContains(self.client.get(reverse("admin:affiliates_affiliatelink_changelist")), "Destinos sem link")
