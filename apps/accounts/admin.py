from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import SocialAccount, User

admin.site.register(User, UserAdmin)


@admin.register(SocialAccount)
class SocialAccountAdmin(admin.ModelAdmin):
    """Somente leitura: criar um vínculo à mão daria acesso à conta. Apagar desconecta."""

    list_display = ("user", "provider", "email", "created_at", "last_login_at")
    search_fields = ("user__username", "email")
    readonly_fields = ("user", "provider", "subject", "email", "created_at", "last_login_at")

    def has_add_permission(self, request):
        return False
