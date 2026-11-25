"""Liveness probe used by the Docker healthcheck.

Deliberately dependency-free: it answers "is this process serving HTTP", not
"are Postgres and Redis reachable". Dependency health lives in
GET /api/health/deps/, which is for humans and for the demo of degraded mode.
"""

from __future__ import annotations

from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET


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
