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
