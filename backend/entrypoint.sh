#!/bin/sh
# Punto de entrada común de backend, worker y beat.
# Las migraciones corren solo en el servicio que define RUN_MIGRATIONS=1
# (el backend), para que worker y beat esperen a un esquema ya migrado.
set -e

if [ "${RUN_MIGRATIONS:-0}" = "1" ]; then
    echo "[entrypoint] applying database migrations"
    python manage.py migrate --noinput

    if [ "${RUN_SEED:-0}" = "1" ]; then
        echo "[entrypoint] seeding demo data"
        python manage.py seed_weather || echo "[entrypoint] seed skipped"
    fi
fi

exec "$@"
