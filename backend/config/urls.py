"""Root URL configuration.

Everything the browser calls lives under /api/ (HTTP) or /ws/ (WebSocket).
nginx proxies both prefixes, so the browser only ever talks to one origin.
"""

from __future__ import annotations

from django.urls import include, path

from config.views import health

urlpatterns = [
    path("api/health/", health, name="health"),
    path("api/", include("weather.urls")),
    path("api/chat/", include("assistant.urls")),
]
