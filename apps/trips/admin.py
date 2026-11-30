from django.contrib import admin

from .models import Trip


@admin.register(Trip)
class TripAdmin(admin.ModelAdmin):
    list_display = ("origin", "destination", "start_date", "end_date", "travelers", "budget", "user")
    list_filter = ("transport_preference", "accommodation_type")
    search_fields = ("origin", "destination", "user__username")
