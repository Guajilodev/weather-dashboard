import logging

from django.http import HttpRequest, JsonResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger("config.views")


@method_decorator(never_cache, name="dispatch")
class HealthView(APIView):
    def get(self, request: Request) -> Response:
        return Response(
            {
                "status": "ok",
                "service": "weather-dashboard-backend",
                "time": timezone.now().isoformat().replace("+00:00", "Z"),
            }
        )


def csrf_failure(request: HttpRequest, reason: str = "") -> JsonResponse:
    logger.warning("csrf rejected path=%s reason=%s", request.path, reason)
    return JsonResponse(
        {
            "error": {
                "status": 403,
                "detail": "Falta el token CSRF o no es válido. Recarga la página e intenta de nuevo.",
            }
        },
        status=403,
    )


def not_found(request: HttpRequest, exception: Exception | None = None) -> JsonResponse:
    return JsonResponse(
        {"error": {"status": 404, "detail": "Ruta no encontrada."}},
        status=404,
    )


def server_error(request: HttpRequest) -> JsonResponse:
    return JsonResponse(
        {"error": {"status": 500, "detail": "Error interno del servidor."}},
        status=500,
    )
