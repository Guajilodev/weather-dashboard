"""Liveness probe used by the Docker healthcheck.

Deliberately dependency-free: it answers "is this process serving HTTP", not
"are Postgres and Redis reachable". Dependency health lives in
GET /api/health/deps/, which is for humans and for the demo of degraded mode.
"""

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
    """CSRF failure rendered in the API's own error envelope.

    Django answers a rejected token with an HTML page by default, which would be
    the single place in this API where the client cannot parse the error. The
    reason string is Django's own and contains no user input.
    """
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
