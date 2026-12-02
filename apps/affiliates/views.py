from django.http import Http404, HttpResponseRedirect
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import services


@extend_schema(exclude=True)
class AffiliateGoView(APIView):
    """
    Registra o clique e redireciona para o parceiro. Público, mas só com link assinado e temporário (gerado pela
    API para uma oferta e um parceiro) e com limite de uso. O destino vem sempre da configuração do parceiro.
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "go"

    def get(self, request, token):
        resolved = services.resolve_click(token)
        if resolved is None:
            raise Http404
        partner, offer, url, user_id = resolved
        services.record_click(partner, offer, url, user_id)
        response = HttpResponseRedirect(url)
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "origin"
        return response
