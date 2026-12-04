from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import DefaultRouter

from apps.accounts.api import SocialAccountViewSet
from apps.accounts.oauth.views import ConnectStart, oauth_callback
from apps.posts.api import MediaAssetViewSet, PostViewSet

router = DefaultRouter()
router.register("accounts", SocialAccountViewSet, basename="account")
router.register("media", MediaAssetViewSet, basename="media")
router.register("posts", PostViewSet, basename="post")

urlpatterns = [
    path("admin/", admin.site.urls),
    path("healthz", lambda r: JsonResponse({"ok": True})),
    path("api/v1/connect/<str:provider>/", ConnectStart.as_view(), name="connect"),
    path("api/v1/", include(router.urls)),
    path("oauth/<str:provider>/callback", oauth_callback, name="oauth-callback"),
    path("api/schema/", SpectacularAPIView.as_view(permission_classes=[]), name="schema"),
    path(
        "api/docs/",
        SpectacularSwaggerView.as_view(url_name="schema", permission_classes=[]),
        name="docs",
    ),
]
