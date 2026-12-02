from django.contrib import admin

from .models import AffiliateClick, AffiliateLink


@admin.register(AffiliateLink)
class AffiliateLinkAdmin(admin.ModelAdmin):
    list_display = ("partner", "destination", "active", "updated_at")
    list_filter = ("partner", "active")
    search_fields = ("destination",)


@admin.register(AffiliateClick)
class AffiliateClickAdmin(admin.ModelAdmin):
    list_display = ("created_at", "partner", "offer_title", "target_host", "user")
    list_filter = ("partner",)
    date_hierarchy = "created_at"
    search_fields = ("offer_title",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
