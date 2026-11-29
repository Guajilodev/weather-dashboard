from __future__ import annotations

import logging

from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

logger = logging.getLogger("weather.api")


@require_GET
@never_cache
def health(request) -> JsonResponse:
    return JsonResponse(
        {
            "status": "ok",
            "service": "weather-dashboard-backend",
            "time": timezone.now().isoformat(),
        }
    )


def csrf_failure(request, reason: str = "") -> JsonResponse:
    logger.warning("csrf rejected path=%s reason=%s", request.path, reason)
    return JsonResponse(
        {
            "error": {
                "status": 403,
                "detail": "Falta el token CSRF o no es válido. Recargá la página e intentá de nuevo.",
            }
        },
        status=403,
    )
