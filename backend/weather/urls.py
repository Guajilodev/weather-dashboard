"""Weather HTTP routes, mounted at /api/."""

from __future__ import annotations

from django.urls import path

from weather import views

urlpatterns = [
    path("weather/", views.WeatherListView.as_view(), name="weather-list"),
    path("weather/export/", views.weather_export_csv, name="weather-export"),
    path("dashboard-data/", views.DashboardDataView.as_view(), name="dashboard-data"),
    path("cities/", views.CitiesView.as_view(), name="cities"),
    path("health/deps/", views.HealthDepsView.as_view(), name="health-deps"),
    path("csrf/", views.CsrfView.as_view(), name="csrf"),
]
