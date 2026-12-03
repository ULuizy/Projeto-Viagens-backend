from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

api_v1 = [
    path("auth/", include("apps.accounts.urls")),
    path("", include("apps.trips.urls")),
    path("", include("apps.search.urls")),
    path("", include("apps.itineraries.urls")),
    path("", include("apps.favorites.urls")),
    path("", include("apps.notifications.urls")),
    path("", include("apps.affiliates.urls")),
    path("", include("apps.billing.urls")),
    path("schema/", SpectacularAPIView.as_view(), name="schema"),
    path("docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
]

urlpatterns = [
    path("api/v1/", include(api_v1)),
    path("admin/", admin.site.urls),
]

if settings.DEBUG and settings.MEDIA_STORAGE == "local":
    # Só desenvolvimento. Em produção use S3/CDN (ou um servidor web) para servir /media/.
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
