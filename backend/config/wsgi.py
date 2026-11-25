"""WSGI entrypoint.

Kept for tooling that expects it (management commands, WSGI-based deploy
targets). The container runs Daphne over ASGI, because HTTP and WebSocket share
the same process there.
"""

from __future__ import annotations

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_wsgi_application()
