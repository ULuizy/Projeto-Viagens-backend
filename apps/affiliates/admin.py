from django.contrib import admin
from django.template.response import TemplateResponse
from django.urls import path

from . import services
from .models import AffiliateClick, AffiliateLink


@admin.register(AffiliateLink)
class AffiliateLinkAdmin(admin.ModelAdmin):
    list_display = ("partner", "destination", "active", "updated_at")
    list_filter = ("partner", "active")
    search_fields = ("destination",)
    change_list_template = "admin/affiliates/affiliatelink/change_list.html"

    def get_urls(self):
        view = self.admin_site.admin_view(self.missing_destinations)
        return [path("sem-link/", view, name="affiliates_missing_destinations"), *super().get_urls()]

    def missing_destinations(self, request):
        context = {
            **self.admin_site.each_context(request),
            "title": "Destinos mais pesquisados sem link próprio",
            "opts": self.model._meta,
            "rows": services.destinations_without_link(),
        }
        return TemplateResponse(request, "admin/affiliates/missing_destinations.html", context)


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
