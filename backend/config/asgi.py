"""ASGI entrypoint: HTTP through Django, WebSockets through Channels.

The WebSocket route is wrapped in AllowedHostsOriginValidator on purpose. Without
an Origin check, any third-party page could open an authenticated-looking socket
to this host (cross-site WebSocket hijacking). There is no user authentication in
this app, but the validator still blocks foreign origins from subscribing to the
live weather feed.
"""

from __future__ import annotations

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

# The Django ASGI application must be built before importing anything that
# touches the app registry (consumers, models).
django_asgi_application = get_asgi_application()

from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import AllowedHostsOriginValidator  # noqa: E402

from weather.routing import websocket_urlpatterns  # noqa: E402

application = ProtocolTypeRouter(
    {
        "http": django_asgi_application,
        "websocket": AllowedHostsOriginValidator(URLRouter(websocket_urlpatterns)),
    }
)
