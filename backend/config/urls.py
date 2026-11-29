from django.urls import include, path

from config.views import HealthView

handler404 = "config.views.not_found"
handler500 = "config.views.server_error"

urlpatterns = [
    path("api/health/", HealthView.as_view(), name="health"),
    path("api/", include("weather.urls")),
    path("api/chat/", include("assistant.urls")),
]
