# Open-Meteo provider and compact dashboard redesign

Replace OpenWeather with Open-Meteo as the single weather provider (no API key), add
condition / feels-like / pressure to stored observations with real backfilled values,
expose forecasts and recent hours, and compact the dashboard layout.

## Specs

- S1 Layout. User: "podemos mejorar distribucion, siento la pagina muy larga y hay que hacer mucho scroll". "esto puede ir al final de la pagina" (the "Estado del sistema" card). "el mapa puede ocuapar toda la final y dividir las cards en tres columnas hacia abajo".
  Agreed order: city selector (full width, slim) → map (full width, ~340px tall) → city cards in a row (3 columns with 3 cities, 2 with 2, 1 with 1) → chart → history table → system status strip → footer.
- S2 Chart. User: "el grafico esta como raro casi no se entiende que grafica, ademas porque lineas".
  Agreed: segmented view `Barras | Evolución | Pronóstico` plus the metric selector. `Barras`: current value per city for the selected metric. `Evolución`: area/line per city over the window, dots visible when a city has few points, gaps are real breaks (no straight line across a missing night), Y axis shows the unit, subtitle uses minutes (`8 min`, never `480 s`). `Pronóstico`: forecast per city for the selected metric, rain probability in the tooltip. Compact height (~280px).
- S3 Table. User: "la tabla deberia empezar con 10 registros y ver que otros datos podemos mostrar porque ocupa todo el ancho pero como que no tiene tanta informacion que lo justifique". User: "y agregar mas datos al grid".
  Agreed: default page size 10, no `ID` column, columns `Ciudad`, `Condición`, `Temperatura`, `Sensación`, `Humedad`, `Viento`, `Presión`, `Fecha y hora`. CSV export carries the same new fields.
- S4 Forecast and recent hours. User: "Pero a ver lo ideal seria poder ver pronosticos tambien, ademas si no hay consultas que se pueda consultar las ultimas 4 horas".
  Agreed: dashboard payload includes a forecast per city (next 5 days, 3-hour step). When a city has fewer than 2 stored observations in the window, the series is completed with the last 4 hours from Open-Meteo, served from Redis only and never inserted into `WeatherData`.
- S5 Real data in new fields. User: "ajsutemos las migraciones tambien para que tengan datos reales y los campos no esten vaciones".
  Agreed: schema migration stays offline (nullable columns); a management command `backfill_weather_details` fills existing rows with real hourly Open-Meteo values (`apparent_temperature`, `pressure_msl`, `weather_code`) matched to the nearest hour per row; `seed_weather` also fills the new fields.
- S6 Provider. User: "Pero a ver, entonces es mejor open-meteo y asi nos eliminamos la api y restricciones de weather". User approval: "eso".
  Agreed: Open-Meteo replaces OpenWeather for current weather, forecast, recent hours, geocoding and the assistant tools. No API key, all `OPENWEATHER_*` settings and env vars removed.

## Contract (shared by backend and frontend units)

Observation (snapshot, WebSocket payload, `cities[].current`):
`{ city, temperature, humidity, wind_speed, feels_like: number|null, pressure: number|null, condition: string, timestamp, age_seconds, source: "live"|"cache"|"db_fallback" }`

`GET /api/dashboard-data/?cities=A,B,C`:
```
{
  generated_at, window_hours, bucket_seconds, refresh_interval_seconds,
  degraded: boolean,
  cities: [{ city, status: "ok"|"no_data", current: Observation|null, stats: CityStats|null,
             coordinates: {lat, lon}|null,
             forecast: [{ timestamp, temperature, humidity, wind_speed,
                          precipitation_probability: number, condition: string }] }],
  series: [{ timestamp, city, temperature, humidity, wind_speed, estimated: boolean }]
}
```
`provider_configured` is removed. `forecast` is `[]` when the provider fails. `estimated: true` marks the Open-Meteo recent-hours points.

`GET /api/weather/` rows and CSV columns:
`id, city, condition, temperature, feels_like, humidity, wind_speed, pressure, timestamp`.

`GET /api/health/deps/`: `openweather` key replaced by `provider: { name: "Open-Meteo" }`; `postgres`, `redis`, `pipeline`, `latest_observations` unchanged.

Units: temperature and feels_like in °C, humidity in %, wind_speed in m/s (`wind_speed_unit=ms`), pressure in hPa (`pressure_msl`), condition is a short neutral-Spanish label derived from the WMO `weather_code` (e.g. `Despejado`, `Parcialmente nublado`, `Lluvia ligera`).

## Tasks

| ID | Specs | Route | Commit |
|----|-------|-------|--------|
| T1 | S3, S4, S5, S6 (backend: provider, model, migration, backfill, seed, API, assistant, tests, env) | delegated writer (parallel with T2, disjoint `backend/` + env files) | `45e0842` |
| T2 | S1, S2, S3, S4 (frontend: layout, cards, chart, table, health strip, types, tests) | delegated writer (parallel with T1, disjoint `frontend/`) | `9cbaad2`, seed fix `063b3a9` |
| T3 | S5 (apply migration + run backfill on the local stack) | inline | n/a (executed) |
| T4 | all (independent verification; Risk items 1 and 5) | delegated verifier | n/a (read-only; probes in `45e0842`) |

## Log

- L1 User: "podemos mejorar distribucion, siento la pagina muy larga y hay que hacer mucho scroll / esto puede ir al final de la pagina / el mapa puede ocuapar toda la final y dividir las cards en tres columnas hacia abajo / el grafico esta como raro casi no se entiende que grafica, ademas porque lineas / la tabla deberia empezar con 10 registros y ver que otros datos podemos mostrar porque ocupa todo el ancho pero como que no tiene tanta informacion que lo justifique"
- L2 User: "Pero a ver lo ideal seria poder ver pronosticos tambien, ademas si no hay consultas que se pueda consultar las ultimas 4 horas"
- L3 User: "y agregar mas datos al grid"
- L4 User: "ajsutemos las migraciones tambien para que tengan datos reales y los campos no esten vaciones"
- L5 Decision: migrations stay offline; real values come from a backfill command (network calls inside migrations are rejected).
- L6 User: "Pero a ver, entonces es mejor open-meteo y asi nos eliminamos la api y restricciones de weather"
- L7 User approval of the unified Open-Meteo plan: "eso"
- L8 Route: T1 and T2 are independent units with disjoint edit surfaces and several minutes of work each, launched together (Writer trigger a). T1 touches stored data and environment (Risk items 1 and 5) → independent verifier T4.
- L9 Execution: T2 round 1 stopped on a surface omission (its tests live in `frontend/tests/**`); parent authorized `frontend/tests/**` + `frontend/e2e/**` and T2 finished green. T1 returned partial for two child-blocked actions applied by the parent: `git rm backend/weather/services/openweather.py` and the `.env.example` Open-Meteo block (policy blocks `.env*` for parent too → user edits it by hand).
- L10 T3 executed: migration `weather.0005_weatherdata_details` applied on the dev stack; `backfill_weather_details` filled 1815/1815 rows (0 nulls left); live probes matched the contract (health `provider:{name:"Open-Meteo"}` with no `detail` key, 9-field rows, forecast 40 slots @3h, no `provider_configured`).
- L11 T4 verdict: S1–S4 PASS, S5 PASS(code)/PARTIAL(live), S6 PASS, every contract block PASS on the live API. Follow-ups: A2 (worker/beat ran 15 h old code and wrote 6 null rows) fixed by recreating both containers + idempotent re-backfill → 0 nulls, new pipeline rows carry details; A3 (`docs/video-guion.md` OpenWeather leftover) fixed; verifier probes pinned as `backend/tests/test_open_meteo_contract.py`. A1: 6 dashboard e2e failed from a pre-existing StrictMode bug in `useCitySelection` (ref mutated inside the setState updater → double-invoke discarded the seed); fixed in `063b3a9`, plus e2e console collector whitelists known antd/findDOMNode and Firefox WS double-mount teardown noise (app errors stay strict). Playwright full run: 36/36 green.
- L12 Security note: during T4 the verifier's authorized tree grep incidentally printed the live `OPENWEATHER_API_KEY` from `.env` and disclosed it. The app no longer reads that variable; treat the key as exposed: delete the `OPENWEATHER_*` lines from the local `.env` and drop/rotate the key at openweathermap.org. (`docs/` and code never contained it.)
- L14 Post-close user report: the Pronóstico view rendered an empty chart. Root cause: Open-Meteo anchors each city's 3h slots to its own local date (BA 18:00Z vs Madrid 20:00Z), so `buildForecast`'s merged grid interleaves value/null per city; with `connectNulls={false}` and dots hidden above 12 points nothing was drawable. The unit fixtures had all cities on one shared grid and the e2e only asserted the subtitle, so both missed it. Fixed in `aa3f2de`: each forecast Line renders on its own contiguous rows (`contiguousRows` helper); evolution keeps real gaps. Added phased-grid unit test + e2e asserting one multi-segment line per city (119 vitest, 38 Playwright green).
