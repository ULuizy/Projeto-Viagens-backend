from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.utils.html import format_html_join

from apps.search.services import usage

from .models import SocialAccount, User
from .plans import apply_plan_dates


@admin.register(User)
class AccountAdmin(UserAdmin):
    """Usuários, com o plano alterável na lista e na ficha."""

    list_display = ("username", "email", "plan", "plan_expires_at", "is_staff")
    list_editable = ("plan",)
    list_filter = ("plan", *UserAdmin.list_filter)
    fieldsets = (
        UserAdmin.fieldsets[0],
        ("Plano", {"fields": ("plan", "plan_source", "plan_started_at", "plan_expires_at", "plan_usage")}),
        *UserAdmin.fieldsets[1:],
    )
    readonly_fields = ("plan_source", "plan_usage")

    def save_model(self, request, obj, form, change):
        apply_plan_dates(obj, form.changed_data)
        super().save_model(request, obj, form, change)

    @admin.display(description="uso no período")
    def plan_usage(self, obj):
        if not obj.pk:
            return "-"
        status = usage.plan_status(obj)
        if status["unlimited"]:
            return "Equipe: sem limite."
        return format_html_join(
            "", "<div>{}: {} de {}</div>",
            ((i["label"], i["used"], "sem limite" if i["limit"] is None else i["limit"]) for i in status["items"]),
        )


@admin.register(SocialAccount)
class SocialAccountAdmin(admin.ModelAdmin):
    """Somente leitura: criar um vínculo à mão daria acesso à conta. Apagar desconecta."""

    list_display = ("user", "provider", "email", "created_at", "last_login_at")
    search_fields = ("user__username", "email")
    readonly_fields = ("user", "provider", "subject", "email", "created_at", "last_login_at")

    def has_add_permission(self, request):
        return False
