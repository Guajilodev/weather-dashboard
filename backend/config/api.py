"""Base view classes for the HTTP API.

There is exactly one rule encoded here, and it exists because a live request
proved it was missing:

    DRF's `APIView.as_view()` wraps the view with `csrf_exempt`, and DRF then
    enforces CSRF only through `SessionAuthentication`. This project has no
    authentication at all (`DEFAULT_AUTHENTICATION_CLASSES = []`), so Django's
    `CsrfViewMiddleware` never ran on the API and `POST /api/chat/messages/`
    answered 201 without any token.

Enforcing CSRF without authentication is defence in depth rather than a fix for
an open hole: with no session cookie there is no ambient credential for a
third-party page to abuse. It is cheap, the client already sends the token, and
the day an authentication class is added the protection is already in place
instead of being a follow-up nobody remembers.
"""

from __future__ import annotations

from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework.views import APIView


@method_decorator(csrf_protect, name="dispatch")
class CsrfProtectedAPIView(APIView):
    """APIView whose unsafe methods require a valid CSRF token.

    `csrf_protect` is a no-op for safe methods, so GET endpoints are unaffected.
    Failures are rendered by `config.views.csrf_failure` (wired through
    `CSRF_FAILURE_VIEW`) so they keep the same JSON error envelope as every other
    error in this API.
    """
