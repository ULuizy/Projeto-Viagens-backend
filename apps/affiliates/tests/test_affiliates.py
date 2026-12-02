"""Afiliados: links montados só com configuração do parceiro, cliques registrados, nada de dados de outro site."""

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
from apps.search.models import Offer
from common.testing import APITestBase, make_trip, make_user

TEMPLATE = "https://exemplo.hoteis.test/aff?dest={destination}&in={check_in}&out={check_out}&g={guests}&h={hotel_name}"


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


@override_settings(AFFILIATE_PARTNERS=["hoteis_com"], HOTEIS_COM_LINK_TEMPLATE=TEMPLATE, AFFILIATE_DYNAMIC_LINKS=True)
class HoteisComLinkTests(AffiliateTestBase):
    def test_template_preserves_dates_guests_and_hotel_with_encoding(self):
        url = get_partner("hoteis_com").build_url(services.context_for(self.hotel()))
        self.assertEqual(
            url,
            "https://exemplo.hoteis.test/aff?dest=Salvador%20%28BA%29&in=2027-01-10&out=2027-01-13&g=2"
            "&h=Hotel%20%26%20Mar%20%3CBahia%3E",
        )

    @override_settings(
        HOTEIS_COM_LINK_TEMPLATE="https://www.hotels.com/affiliate?landingPage={landing}&camref=CAM&creativeref=CRE&adref=ADR",
        HOTEIS_COM_LANDING_TEMPLATE=(
            "https://www.hoteis.com/Hotel-Search?destination={destination}&flexibility=0_DAY&d1={check_in}"
            "&startDate={check_in}&d2={check_out}&endDate={check_out}&adults={guests}&rooms=1"
        ),
    )
    def test_landing_page_is_encoded_twice_like_the_program_link_and_tracking_ids_stay_literal(self):
        from apps.affiliates.partners.base import LinkContext

        context = LinkContext(destination="Porto Seguro, Bahia (estado), Brasil", check_in=date(2026, 12, 15),
                              check_out=date(2026, 12, 16), guests=2, hotel_name="Hotel X")
        built = get_partner("hoteis_com").build(context)
        self.assertEqual(
            built.url,
            "https://www.hotels.com/affiliate?landingPage="
            "https%3A%2F%2Fwww.hoteis.com%2FHotel-Search%3Fdestination%3DPorto%2BSeguro%252C%2BBahia%2B%2528estado%2529"
            "%252C%2BBrasil%26flexibility%3D0_DAY%26d1%3D2026-12-15%26startDate%3D2026-12-15%26d2%3D2026-12-16"
            "%26endDate%3D2026-12-16%26adults%3D2%26rooms%3D1&camref=CAM&creativeref=CRE&adref=ADR",
        )
        self.assertFalse(built.exact)  # a página de destino não identifica a hospedagem: "Consultar"

    @override_settings(
        HOTEIS_COM_LINK_TEMPLATE="https://www.hotels.com/affiliate?landingPage={landing}&camref=CAM",
        HOTEIS_COM_LANDING_TEMPLATE="https://www.hoteis.com/Hotel-Search?destination={city}&adults={guests}",
    )
    def test_city_placeholder_drops_state_suffix(self):
        url = get_partner("hoteis_com").build_url(services.context_for(self.hotel()))
        self.assertIn("destination%3DSalvador%26adults%3D2", url)

    @override_settings(HOTEIS_COM_LINK_TEMPLATE="https://www.hotels.com/affiliate?landingPage={landing}&camref=CAM", HOTEIS_COM_LANDING_TEMPLATE="")
    def test_landing_marker_without_landing_template_yields_no_link(self):
        self.assertEqual(get_partner("hoteis_com").build_url(services.context_for(self.hotel())), "")

    def test_unknown_placeholder_or_unsafe_scheme_yields_no_link(self):
        partner, context = get_partner("hoteis_com"), services.context_for(self.hotel())
        with override_settings(HOTEIS_COM_LINK_TEMPLATE="https://x.test/?id={affiliate_secret}"):
            self.assertEqual(partner.build_url(context), "")
        with override_settings(HOTEIS_COM_LINK_TEMPLATE="http://x.test/?d={destination}"):
            self.assertEqual(partner.build_url(context), "")
        with override_settings(HOTEIS_COM_LINK_TEMPLATE="javascript:alert({destination})"):
            self.assertEqual(partner.build_url(context), "")

    @override_settings(HOTEIS_COM_LINK_TEMPLATE="")
    def test_registered_links_by_destination_then_general(self):
        partner, context = get_partner("hoteis_com"), services.context_for(self.hotel())
        self.assertEqual(partner.build_url(context), "")  # nada configurado: sem botão
        AffiliateLink.objects.create(partner="hoteis_com", destination="", url="https://geral.hoteis.test/x")
        cache.clear()
        self.assertEqual(partner.build_url(context), "https://geral.hoteis.test/x")
        AffiliateLink.objects.create(partner="hoteis_com", destination="Salvador", url="https://salvador.hoteis.test/y")
        cache.clear()
        self.assertEqual(partner.build_url(context), "https://salvador.hoteis.test/y")

    def test_disabled_partner_is_unavailable(self):
        with override_settings(AFFILIATE_PARTNERS=[]):
            self.assertIsNone(get_partner("hoteis_com"))
            self.assertEqual(services.booking_links(self.hotel()), [])


@override_settings(AFFILIATE_PARTNERS=["hoteis_com"], HOTEIS_COM_LINK_TEMPLATE=TEMPLATE, AFFILIATE_DYNAMIC_LINKS=True)
class BookingLinksTests(AffiliateTestBase):
    def deals(self):
        return [
            {"source": "Booking.com", "rate_per_night": "280.00", "free_cancellation": True},
            {"source": "Hotels.com", "rate_per_night": "299.00", "free_cancellation": False},
        ]

    @override_settings(AFFILIATE_SHOW_PRICES=True)
    def test_price_shown_is_the_partner_own_never_another_site(self):
        link = services.booking_links(self.hotel(deals=self.deals()))[0]
        self.assertEqual((link["partner"], link["matches_property"], link["price_per_night"], link["listed_source"]),
                         ("hoteis_com", True, Decimal("299.00"), "Hotels.com"))
        only_booking = services.booking_links(self.hotel(deals=self.deals()[:1]))[0]
        self.assertIsNone(only_booking["price_per_night"])  # parceiro não listado: nunca mostra o preço do Booking
        self.assertFalse(only_booking["matches_property"])  # sem confirmação de que ele lista a hospedagem: "Consultar"

    def test_prices_are_hidden_by_default(self):
        link = services.booking_links(self.hotel(deals=self.deals()))[0]
        self.assertEqual((link["matches_property"], link["price_per_night"]), (True, None))

    @override_settings(AFFILIATE_SHOW_PRICES=True, HOTEIS_COM_LINK_TEMPLATE="https://x.hoteis.test/?d={destination}&in={check_in}&out={check_out}&g={guests}")
    def test_template_without_hotel_name_is_a_destination_search_without_price(self):
        link = services.booking_links(self.hotel(deals=self.deals()))[0]
        self.assertEqual((link["matches_property"], link["price_per_night"]), (False, None))

    @override_settings(AFFILIATE_SHOW_PRICES=True, HOTEIS_COM_LINK_TEMPLATE="")
    def test_registered_destination_link_is_a_search_never_an_exact_match(self):
        AffiliateLink.objects.create(partner="hoteis_com", destination="Salvador", url="https://salvador.hoteis.test/y")
        cache.clear()
        link = services.booking_links(self.hotel(deals=self.deals()))[0]
        self.assertEqual((link["matches_property"], link["price_per_night"]), (False, None))

    def test_booking_links_reach_the_api_without_exposing_the_built_url(self):
        hotel = self.hotel(deals=self.deals())
        job = self.run_search(self.trip, ["accommodation"])
        hotel.search_job = job
        hotel.save()
        self.login(self.user)
        data = self.client.get(reverse("search-offers", args=[job.pk]), {"category": "accommodation"}).json()
        item = next(o for o in data["results"] if o["id"] == hotel.pk)
        link = item["booking_links"][0]
        self.assertTrue(link["url"].startswith("http://testserver/api/v1/go/"))
        self.assertIn("comissão", link["disclosure"])
        self.assertIn("Hoteis.com", link["disclosure"])
        self.assertNotIn("exemplo.hoteis.test", link["url"])
        self.assertEqual([d["source"] for d in item["deals"]], ["Booking.com", "Hotels.com"])


@override_settings(AFFILIATE_PARTNERS=["hoteis_com"], HOTEIS_COM_LINK_TEMPLATE=TEMPLATE, AFFILIATE_DYNAMIC_LINKS=True)
class GoRedirectTests(AffiliateTestBase):
    def test_click_is_recorded_and_redirects_to_the_partner(self):
        offer = self.hotel()
        path = services.signed_path(offer, get_partner("hoteis_com"), self.user)
        response = self.client.get(path)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("https://exemplo.hoteis.test/aff?dest=Salvador"))
        self.assertEqual(response["Cache-Control"], "no-store")
        click = AffiliateClick.objects.get()
        self.assertEqual((click.partner, click.offer_id, click.user_id, click.target_host),
                         ("hoteis_com", offer.pk, self.user.pk, "exemplo.hoteis.test"))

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


OFFICIAL = (
    "https://www.hotels.com/affiliate?landingPage=https%3A%2F%2Fwww.hoteis.com%2FHotel-Search%3Fdestination%3DPorto%2BSeguro"
    "%252C%2BBahia%26regionId%3D6053146%26startDate%3D2026-12-15%26endDate%3D2026-12-16%26adults%3D2&camref=C1&creativeref=R2&adref=A3"
)


@override_settings(AFFILIATE_PARTNERS=["hoteis_com"], HOTEIS_COM_LINK_TEMPLATE=TEMPLATE, AFFILIATE_DYNAMIC_LINKS=False)
class DynamicLinksLockTests(AffiliateTestBase):
    """Sem autorização por escrito do programa, nenhum link oficial é modificado."""

    def test_templates_are_ignored_while_the_lock_is_on(self):
        self.assertEqual(get_partner("hoteis_com").build_url(services.context_for(self.hotel())), "")
        self.assertEqual(services.booking_links(self.hotel()), [])

    def test_registered_official_links_are_returned_byte_for_byte(self):
        self.trip.destination = "Porto Seguro (BA)"
        self.trip.save()
        AffiliateLink.objects.create(partner="hoteis_com", destination="Porto Seguro", url=OFFICIAL)
        cache.clear()
        offer = self.hotel()
        built = get_partner("hoteis_com").build(services.context_for(offer), offer)
        self.assertEqual((built.url, built.exact), (OFFICIAL, False))
        response = self.client.get(services.signed_path(offer, get_partner("hoteis_com")))
        self.assertEqual(response["Location"], OFFICIAL)  # nada de landingPage/camref/creativeref/adref alterado

    def test_general_link_is_the_fallback_for_destinations_without_their_own(self):
        AffiliateLink.objects.create(partner="hoteis_com", destination="", url="https://www.hotels.com/affiliate?landingPage=geral&camref=C1")
        AffiliateLink.objects.create(partner="hoteis_com", destination="Porto Seguro", url=OFFICIAL)
        cache.clear()
        link = services.booking_links(self.hotel())[0]  # viagem para Salvador
        self.assertEqual(link["matches_property"], False)
        offer = self.hotel()
        self.assertEqual(get_partner("hoteis_com").build(services.context_for(offer), offer).url,
                         "https://www.hotels.com/affiliate?landingPage=geral&camref=C1")
