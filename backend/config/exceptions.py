import logging
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger("config.exceptions")


def api_exception_handler(exc: Exception, context: dict[str, Any]) -> Response:
    if isinstance(exc, DjangoValidationError):
        exc = DRFValidationError(detail=exc.messages)

    response = drf_exception_handler(exc, context)

    view = context.get("view")
    view_name = view.__class__.__name__ if view is not None else "unknown"

    if response is None:
        logger.exception("unhandled error in %s", view_name)
        return Response(
            {"error": {"status": 500, "detail": "Error interno del servidor."}},
            status=500,
        )

    logger.warning(
        "api error %s in %s: %s",
        response.status_code,
        view_name,
        response.data,
    )
    response.data = {"error": {"status": response.status_code, "detail": response.data}}
    return response
