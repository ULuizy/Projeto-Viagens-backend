from django.urls import path

from . import views

urlpatterns = [
    path("register/", views.RegisterView.as_view(), name="auth-register"),
    path("login/", views.LoginView.as_view(), name="auth-login"),
    path("refresh/", views.RefreshView.as_view(), name="auth-refresh"),
    path("logout/", views.LogoutView.as_view(), name="auth-logout"),
    path("google/nonce/", views.GoogleNonceView.as_view(), name="auth-google-nonce"),
    path("google/", views.GoogleLoginView.as_view(), name="auth-google"),
    path("google/connect/", views.GoogleConnectView.as_view(), name="auth-google-connect"),
    path("google/disconnect/", views.GoogleDisconnectView.as_view(), name="auth-google-disconnect"),
    path("me/", views.MeView.as_view(), name="auth-me"),
    path("me/avatar/", views.AvatarView.as_view(), name="auth-avatar"),
]
