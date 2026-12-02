from django.urls import path

from . import views

urlpatterns = [
    path("go/<str:token>/", views.AffiliateGoView.as_view(), name="affiliate-go"),
]
