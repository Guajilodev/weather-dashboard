from django.urls import path

from weather.consumers import WeatherConsumer

websocket_urlpatterns = [
    path("ws/weather/", WeatherConsumer.as_asgi()),
]
