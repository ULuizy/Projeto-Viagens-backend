from django.conf import settings
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.services import is_native_client

from . import services, stripe_api
from .serializers import (
    BillingOverviewSerializer,
    CheckoutSerializer,
    ConfirmSerializer,
    PaymentSerializer,
    PortalSerializer,
    RedirectSerializer,
)


def _no_store(data):
    response = Response(data)
    response["Cache-Control"] = "no-store"
    return response


class PaymentThrottled(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "billing"


@extend_schema(tags=["billing"])
class BillingView(APIView):
    @extend_schema(summary="Minha assinatura, pagamentos e preços", responses=BillingOverviewSerializer)
    def get(self, request):
        return _no_store(BillingOverviewSerializer(services.overview(request.user)).data)


@extend_schema(tags=["billing"])
class CheckoutView(PaymentThrottled):
    @extend_schema(
        summary="Abrir a página de pagamento do Stripe",
        request=CheckoutSerializer,
        responses={200: RedirectSerializer, 403: None, 409: None, 502: None, 503: None},
    )
    def post(self, request):
        # As lojas de apps têm regras próprias para vender recursos digitais: a compra é feita só no site.
        if is_native_client(request) and not settings.BILLING_NATIVE_CHECKOUT:
            raise PermissionDenied("A compra de planos não está disponível no aplicativo.", code="native_checkout")
        payload = CheckoutSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        return _no_store({"url": services.create_checkout(request.user, **payload.validated_data)})


@extend_schema(tags=["billing"])
class PortalView(PaymentThrottled):
    @extend_schema(summary="Abrir o portal do cliente (cartão, recibos, cancelamento)", request=PortalSerializer, responses=RedirectSerializer)
    def post(self, request):
        if is_native_client(request) and not settings.BILLING_NATIVE_CHECKOUT:
            raise PermissionDenied("Gerencie o pagamento pelo site.", code="native_checkout")
        payload = PortalSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        return _no_store({"url": services.create_portal(request.user, **payload.validated_data)})


@extend_schema(tags=["billing"])
class ConfirmView(PaymentThrottled):
    @extend_schema(summary="Confirmar o retorno do pagamento", request=ConfirmSerializer, responses=PaymentSerializer)
    def post(self, request):
        payload = ConfirmSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        return _no_store(PaymentSerializer(services.confirm_session(request.user, payload.validated_data["session_id"])).data)


@extend_schema(exclude=True)
class WebhookView(APIView):
    """Chamado pelo Stripe. A autenticidade vem da assinatura do corpo, não de usuário nem cookie."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = []

    def post(self, request):
        event = stripe_api.verify_event(request.body, request.headers.get("Stripe-Signature"))  # corpo cru, antes de interpretar
        services.handle_event(event)
        return Response(status=status.HTTP_200_OK)
