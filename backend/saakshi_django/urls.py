"""Root URL configuration for SAAKSHI Django backend."""

from django.urls import include, path

urlpatterns = [
    path("", include("vision_api.urls")),
]
