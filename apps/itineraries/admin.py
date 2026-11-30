from django.contrib import admin

from .models import Itinerary, ItineraryDay, ItineraryItem


class ItineraryItemInline(admin.TabularInline):
    model = ItineraryItem
    extra = 0
    raw_id_fields = ("offer",)


@admin.register(Itinerary)
class ItineraryAdmin(admin.ModelAdmin):
    list_display = ("name", "trip", "updated_at")


@admin.register(ItineraryDay)
class ItineraryDayAdmin(admin.ModelAdmin):
    list_display = ("itinerary", "number", "date")
    inlines = [ItineraryItemInline]
