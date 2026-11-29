from __future__ import annotations

import logging
from typing import Any

from celery import shared_task

from weather.services import snapshots

logger = logging.getLogger("weather.tasks")


@shared_task(name="weather.refresh_tracked_cities", ignore_result=True)
def refresh_tracked_cities() -> dict[str, Any]:
    cities = snapshots.tracked_cities()

    if not cities:
        logger.debug("refresh tick: no tracked cities")
        return {"cities": 0, "created": 0, "skipped": 0, "failed": 0}

    created = 0
    skipped = 0
    failed = 0

    for city in cities:
        try:
            row, was_created = snapshots.refresh_city(city)
        except Exception:
            logger.exception("refresh tick: unexpected error city=%s", city)
            failed += 1
            continue

        if row is None:
            failed += 1
        elif was_created:
            created += 1
        else:
            skipped += 1

    logger.info(
        "refresh tick done cities=%s created=%s skipped=%s failed=%s",
        len(cities),
        created,
        skipped,
        failed,
    )
    return {
        "cities": len(cities),
        "created": created,
        "skipped": skipped,
        "failed": failed,
    }
