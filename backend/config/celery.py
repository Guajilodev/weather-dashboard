"""Celery wiring.

Only one periodic task exists: refreshing the cities the dashboard is currently
watching. Results are intentionally not persisted (`CELERY_TASK_IGNORE_RESULT`):
nobody reads them, and the database row plus the WebSocket broadcast are the
real output of the task.
"""

from __future__ import annotations

import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("weather_dashboard")

# All Celery settings live in the CELERY_* namespace of Django settings so there
# is a single source of configuration truth.
app.config_from_object("django.conf:settings", namespace="CELERY")

# Picks up <app>/tasks.py for every app in INSTALLED_APPS.
app.autodiscover_tasks()
