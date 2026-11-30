from django.contrib import admin

from .models import Offer, SearchJob


@admin.register(Offer)
class OfferAdmin(admin.ModelAdmin):
    list_display = ("title", "category", "kind", "data_kind", "price", "currency", "price_unit", "provider", "retrieved_at")
    list_filter = ("category", "data_kind", "provider")
    search_fields = ("title",)


@admin.register(SearchJob)
class SearchJobAdmin(admin.ModelAdmin):
    list_display = ("id", "trip", "status", "offers_count", "created_at", "finished_at")
    list_filter = ("status",)
