"""Uniform JSON error envelope.

Every failure the API can produce reaches the client in the same shape, so the
React client has exactly one error-rendering path:

    {"error": {"status": 400, "detail": {...} | "..."}}
"""

from __future__ import annotations

import logging
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger("weather.api")


def api_exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    # Validation helpers in weather/validation.py are framework-agnostic on
    # purpose: agent tools and management commands use them without pulling in
    # DRF. Their errors become 400s at this single boundary.
    if isinstance(exc, DjangoValidationError):
        exc = DRFValidationError(detail=getattr(exc, "messages", [str(exc)]))

    response = drf_exception_handler(exc, context)

    view = context.get("view")
    view_name = view.__class__.__name__ if view is not None else "unknown"

    if response is None:
        # Not a DRF-handled exception: log it with the traceback and let Django
        # turn it into a 500. Never leak internals to the client.
        logger.exception("unhandled error in %s", view_name)
        return None

    detail = response.data
    if not isinstance(detail, (dict, list, str)):
        detail = str(detail)

    logger.warning(
        "api error %s in %s: %s",
        response.status_code,
        view_name,
        detail if isinstance(detail, str) else "<structured>",
    )

    response.data = {"error": {"status": response.status_code, "detail": detail}}
    return response
