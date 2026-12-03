from django.contrib import admin, messages
from django.core.cache import cache
from django.shortcuts import redirect
from django.urls import path, reverse
from django.views.decorators.http import require_POST
from django.template.response import TemplateResponse
from django.utils import timezone

from .models import Offer, ProviderCall, ProviderStatus, SearchJob, UsageCounter
from .services import status


@admin.register(Offer)
class OfferAdmin(admin.ModelAdmin):
    list_display = ("title", "category", "kind", "data_kind", "price", "currency", "price_unit", "provider", "retrieved_at")
    list_filter = ("category", "data_kind", "provider")
    search_fields = ("title",)


@admin.register(SearchJob)
class SearchJobAdmin(admin.ModelAdmin):
    list_display = ("id", "trip", "status", "offers_count", "created_at", "finished_at")
    list_filter = ("status",)


@admin.register(ProviderCall)
class ProviderCallAdmin(admin.ModelAdmin):
    list_display = ("created_at", "provider", "operation", "status_code", "ok", "duration_ms", "error")
    list_filter = ("provider", "ok")
    date_hierarchy = "created_at"
    readonly_fields = [f.name for f in ProviderCall._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(ProviderStatus)
class ProviderStatusAdmin(admin.ModelAdmin):
    """Painel somente leitura com o estado de cada conexão externa (sem fazer chamadas)."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_urls(self):
        custom = [path("test/<str:api>/", self.admin_site.admin_view(require_POST(self.test_connection)), name="search_providerstatus_test")]
        return custom + super().get_urls()

    def test_connection(self, request, api):
        """Testa uma API com uma chamada mínima. Limitado a 1 teste por API a cada 10 s, para não gastar cota."""
        if not cache.add(f"api-check:{api}", 1, timeout=10):
            messages.warning(request, "Aguarde alguns segundos antes de testar esta API de novo.")
        else:
            result = status.run_check(api)
            if result is None:
                messages.info(request, "Esta integração ainda não tem teste de conexão (pendente de acesso).")
            else:
                (messages.success if result.ok else messages.error)(request, result.message)
        return redirect(reverse("admin:search_providerstatus_changelist"))

    def changelist_view(self, request, extra_context=None):
        context = {
            **self.admin_site.each_context(request),
            "title": "Estado das conexões com as APIs",
            "opts": self.model._meta,
            "apis": status.attach_real_quotas(status.collect()),
            "now": timezone.now(),
        }
        return TemplateResponse(request, "admin/search/provider_status.html", context)


@admin.register(UsageCounter)
class UsageCounterAdmin(admin.ModelAdmin):
    """Consumo por usuário e dia. Apagar uma linha devolve o que foi consumido naquele dia."""

    list_display = ("day", "user", "plan", "action", "count")
    list_filter = ("action", "plan")
    date_hierarchy = "day"
    search_fields = ("user__username",)
    readonly_fields = ("user", "action", "day", "plan", "count")

    def has_add_permission(self, request):
        return False
