from django.contrib import admin

from .models import BillingCustomer, Payment, StripeEvent, Subscription


class ReadOnlyAdmin(admin.ModelAdmin):
    """Espelho do Stripe: alterações e reembolsos são feitos no painel do Stripe e chegam por webhook."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Payment)
class PaymentAdmin(ReadOnlyAdmin):
    list_display = ("created_at", "user", "plan", "amount", "currency", "status", "livemode")
    list_filter = ("status", "plan", "currency", "livemode")
    search_fields = ("user__username", "user__email", "stripe_session_id", "stripe_payment_intent", "stripe_invoice_id")
    exclude = ("checkout_url",)


@admin.register(Subscription)
class SubscriptionAdmin(ReadOnlyAdmin):
    list_display = ("user", "plan", "status", "currency", "current_period_end", "cancel_at_period_end", "livemode")
    list_filter = ("status", "livemode")
    search_fields = ("user__username", "user__email", "stripe_id")


@admin.register(BillingCustomer)
class BillingCustomerAdmin(ReadOnlyAdmin):
    list_display = ("user", "stripe_id", "livemode", "created_at")
    search_fields = ("user__username", "stripe_id")


@admin.register(StripeEvent)
class StripeEventAdmin(ReadOnlyAdmin):
    list_display = ("processed_at", "type", "event_id", "livemode")
    list_filter = ("type", "livemode")
