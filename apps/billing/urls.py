from django.urls import path

from . import views

urlpatterns = [
    path("billing/", views.BillingView.as_view(), name="billing"),
    path("billing/checkout/", views.CheckoutView.as_view(), name="billing-checkout"),
    path("billing/portal/", views.PortalView.as_view(), name="billing-portal"),
    path("billing/confirm/", views.ConfirmView.as_view(), name="billing-confirm"),
    path("billing/webhook/", views.WebhookView.as_view(), name="billing-webhook"),
]
