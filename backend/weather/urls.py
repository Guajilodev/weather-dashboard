from django.urls import path

from weather import views

urlpatterns = [
    path("weather/", views.WeatherListView.as_view(), name="weather-list"),
    path("weather/export/", views.WeatherExportView.as_view(), name="weather-export"),
    path("dashboard-data/", views.DashboardDataView.as_view(), name="dashboard-data"),
    path("cities/", views.CitiesView.as_view(), name="cities"),
    path("cities/search/", views.CitySearchView.as_view(), name="city-search"),
    path("health/deps/", views.HealthDepsView.as_view(), name="health-deps"),
    path("csrf/", views.CsrfView.as_view(), name="csrf"),
]
