import logging

from celery import shared_task

from weather.services import openweather, snapshots

logger = logging.getLogger("weather.tasks")


@shared_task(name="weather.refresh_tracked_cities")
def refresh_tracked_cities() -> dict[str, int]:
    cities = snapshots.tracked_cities()
    if not cities:
        return {"cities": 0, "created": 0, "skipped": 0, "failed": 0}

    if not openweather.is_configured():
        return {"cities": len(cities), "created": 0, "skipped": len(cities), "failed": 0}

    created = 0
    skipped = 0
    failed = 0

    for city in cities:
        if snapshots.is_negatively_cached(city):
            skipped += 1
            continue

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
