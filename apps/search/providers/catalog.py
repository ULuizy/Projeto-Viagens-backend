"""
Catálogo dos provedores: apelido -> classe.

SEARCH_PROVIDERS aceita estes apelidos (ou caminhos completos de classe). Para trocar de fornecedor,
basta alterar a lista no .env: views, serviços e frontend não mudam. Cada fornecedor fica em sua
própria subpasta por categoria.
"""

P = "apps.search.providers"

CATALOG = {
    # Restaurantes, bares e atrações
    "google_places_restaurants": f"{P}.restaurants.google_places.GooglePlacesRestaurantProvider",
    "google_places_attractions": f"{P}.attractions.google_places.GooglePlacesAttractionProvider",
    "nominatim_restaurants": f"{P}.restaurants.nominatim.NominatimRestaurantProvider",
    "nominatim_attractions": f"{P}.attractions.nominatim.NominatimAttractionProvider",
    "nominatim_accommodations": f"{P}.accommodations.nominatim.NominatimAccommodationProvider",
    "osm_restaurants": f"{P}.restaurants.osm.OsmRestaurantProvider",
    "osm_attractions": f"{P}.attractions.osm.OsmAttractionProvider",
    # Hospedagem
    "google_places_accommodations": f"{P}.accommodations.google_places.GooglePlacesAccommodationProvider",
    "serpapi_hotels": f"{P}.accommodations.serpapi.SerpApiHotelProvider",
    "osm_accommodations": f"{P}.accommodations.osm.OsmAccommodationProvider",
    "booking_accommodations": f"{P}.accommodations.booking.BookingAccommodationProvider",
    # Passagens aéreas
    "serpapi_flights": f"{P}.flights.serpapi.SerpApiFlightProvider",
    # Passagens rodoviárias (acesso comercial pendente)
    "busbud_buses": f"{P}.buses.busbud.BusbudBusProvider",
    "clickbus_buses": f"{P}.buses.clickbus.ClickBusBusProvider",
    "buson_buses": f"{P}.buses.buson.BusonBusProvider",
    # Demonstração (dados fictícios, sempre sinalizados)
    "demo_flights": f"{P}.flights.demo.DemoFlightProvider",
    "demo_buses": f"{P}.buses.demo.DemoBusProvider",
    "demo_accommodations": f"{P}.accommodations.demo.DemoAccommodationProvider",
    "demo_restaurants": f"{P}.restaurants.demo.DemoRestaurantProvider",
    "demo_attractions": f"{P}.attractions.demo.DemoAttractionProvider",
}


def resolve(entry):
    return CATALOG.get(entry, entry)
