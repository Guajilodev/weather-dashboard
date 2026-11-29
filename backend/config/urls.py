from __future__ import annotations

from django.urls import include, path

from config.views import health

urlpatterns = [
    path("api/health/", health, name="health"),
    path("api/", include("weather.urls")),
    path("api/chat/", include("assistant.urls")),
]
