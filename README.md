# Weather Dashboard

Aplicación full stack para monitoreo y comparación climática de hasta tres ciudades en tiempo real. Combina almacenamiento histórico en PostgreSQL, caché y mensajería en Redis, actualizaciones por WebSocket y un asistente conversacional con herramientas tipadas.

## Inicio rápido

El proveedor meteorológico (Open-Meteo) no requiere API key, por lo que el stack funciona desde el primer arranque sin configuración adicional. Para habilitar el chat con IA, copia `.env.example` a `.env` y define `LLM_API_KEY`.

```bash
cp .env.example .env      # opcional: necesario solo para configurar LLM_API_KEY
docker compose up --build
```

El primer arranque ejecuta automáticamente las migraciones y siembra 24 h de datos demo (`seed_weather`).

Para desarrollo local con recarga automática en backend y frontend (si alternás entre modo normal y dev, incluí `--build` para reconstruir la imagen correspondiente):

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```

Para reiniciar la base de datos limpia desde cero:

```bash
docker compose down && docker volume rm weather-dashboard_pgdata
```

Si exponés la app bajo un dominio propio con HTTPS (proxy inverso o Cloudflare Tunnel), sumá el dominio a `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS` (con `https://`), activá `DJANGO_SECURE_COOKIES=True` y, en modo dev, agregalo a `VITE_ALLOWED_HOSTS`.

| Servicio | URL |
| --- | --- |
| Dashboard | http://localhost:8080 |
| API REST | http://localhost:8080/api/ |
| WebSocket | ws://localhost:8080/ws/weather/ |
| Backend directo (debug) | http://localhost:8000/api/health/ |

### Verificación rápida

```bash
curl -s localhost:8080/api/health/deps/ | jq
curl -s 'localhost:8080/api/cities/' | jq
curl -s 'localhost:8080/api/weather/?city=Madrid&page=1&page_size=3' | jq '.count, .next'
curl -s 'localhost:8080/api/dashboard-data/?cities=Madrid,Lima' | jq '.cities[].current.source'
curl -s -o /dev/null -D- 'localhost:8080/api/weather/export/?city=Madrid' | grep -i content-disposition
```

---

## Arquitectura

```text
                        ┌───────────────────────────────────────────┐
   Navegador            │  frontend (nginx)                         │
   ──────────▶          │  · sirve el build de Vite/React           │
                        │  · proxy /api/*  ──▶ backend:8000         │
                        │  · proxy /ws/*   ──▶ backend:8000 (WS)    │
                        └───────────────────┬───────────────────────┘
                                            │  mismo origen (sin CORS)
                        ┌───────────────────▼───────────────────────┐
                        │  backend (Daphne, ASGI)                   │
                        │  Django 6 · DRF · Channels 4              │
                        │                                           │
                        │  weather/services/snapshots.py            │
                        │  weather/queries.py                       │
                        │  weather/consumers.py                     │
                        │  assistant/agent.py + tools.py            │
                        └───────┬───────────────┬───────────────────┘
                                │               │
                     ┌──────────▼─────┐  ┌──────▼─────────┐
                     │ Redis          │  │ PostgreSQL     │
                     │ db0 caché      │  │ histórico      │
                     │ db1 channels   │  │ chat y runs    │
                     │ db2 celery     │  │                │
                     └──────────▲─────┘  └──────▲─────────┘
                                │               │
                     ┌──────────┴───────────────┴─────────┐
                     │  worker + beat (Celery)            │
                     │  refresca ciudades activas c/30s   │
                     └────────────────┬───────────────────┘
                                      │
                                Open-Meteo API
```

### Decisiones técnicas principales

- **Tiempo real con Celery (`beat` + `worker`):** cada **30 segundos** (`WEATHER_FETCH_INTERVAL_SECONDS`), `beat` encola la tarea `weather.refresh_tracked_cities` en Redis (`db2`), descartándola si se atrasa más de 60 s (`expires = 2 × intervalo`). El `worker` consulta en `TrackedCity` solo las ciudades pedidas en los últimos **10 minutos** (`WEATHER_TRACKED_CITY_WINDOW_MINUTES`), saltea las que estén en caché negativo (15 s), consulta Open-Meteo, guarda la lectura en PostgreSQL, actualiza Redis (`db0`) y emite por WebSocket (`db1`). Este refresco **no** renueva la ventana de 10 minutos, así que las ciudades sin actividad dejan de consultarse automáticamente.
- **Ventana única de frescura:** `WEATHER_FETCH_INTERVAL_SECONDS` (30 s) controla el TTL de caché, la ventana de deduplicación de escrituras y el intervalo de Celery beat para mantener sincronizado el pipeline.
- **Redis segmentado por propósito:** `db0` para caché de snapshots/sesiones, `db1` para el channel layer de Channels y `db2` para el broker de Celery.
- **Mismo origen vía Nginx:** Nginx sirve el frontend y proxya `/api` y `/ws` al backend usando el DNS interno de Docker (`127.0.0.11`), evitando problemas de CORS y resolviendo nuevas IPs del backend tras recreaciones sin reiniciar el proxy.
- **Endpoint compuesto para el tablero:** `/api/dashboard-data/` entrega en una sola respuesta las ciudades seleccionadas, su pronóstico, la serie temporal y los resúmenes estadísticos para evitar desfasajes entre tarjetas, mapa y gráficos.
- **Agrupación en SQL y serialización explícita:** las series históricas se agrupan en PostgreSQL por intervalos según la ventana (`bucket = ventana / 180`) y los valores `Decimal` se serializan como `float` con timestamps ISO-8601 en UTC (`Z`).
- **Gestión de dependencias con pnpm:** `frozen-lockfile`, aislamiento de dependencias y cuarentena de paquetes (`minimum-release-age`) configurados en `frontend/.npmrc` y `frontend/pnpm-workspace.yaml`.

---

## Modelo de datos

- **`WeatherData`:** `city`, `temperature`, `humidity` (0–100), `wind_speed`, `feels_like`, `pressure`, `condition`, `timestamp`, con índice compuesto `(city, timestamp DESC)`.
- **`TrackedCity`:** `city` (única), `latitude`, `longitude`, `last_requested_at`.
- **`Conversation`:** `title`, `session_key` (aislamiento por sesión), `created_at`, `updated_at`.
- **`Message` / `AgentRun` / `ToolCall`:** historial de chat, estado de ejecución, modelo, latencia y registro de llamadas a herramientas.

---

## API principal

| Método | Ruta | Descripción |
| --- | --- | --- |
| `GET` | `/api/weather/?city=&from=&to=&page=&page_size=` | Historial paginado (`page_size` máx. 100) |
| `GET` | `/api/weather/export/?city=&from=&to=` | Exportación CSV en streaming |
| `GET` | `/api/dashboard-data/?cities=A,B,C` | Snapshot actual, pronóstico, estadísticas y serie |
| `GET` | `/api/cities/` | Catálogo de ciudades disponibles con coordenadas |
| `GET` | `/api/health/deps/` | Estado de PostgreSQL, Redis, proveedor y pipeline |
| `GET` | `/api/health/` | Liveness check sin dependencias |
| `GET` | `/api/csrf/` | Emisión de cookie CSRF |
| `WS` | `/ws/weather/` | Suscripción a actualizaciones en tiempo real |
| `GET/POST` | `/api/chat/conversations/` | Listar (máx. 50) o crear conversación de la sesión |
| `GET/DELETE` | `/api/chat/conversations/<id>/` | Detalle o eliminación de conversación propia |
| `POST` | `/api/chat/messages/` | Enviar consulta al asistente y obtener evidencia |
| `POST` | `/api/chat/messages/stream/` | Enviar consulta al asistente con streaming SSE (`status`, `delta`, `done`) |

---

## Resiliencia

Cada consulta de clima sigue cuatro niveles de respaldo en orden:

1. **Caché en Redis:** devuelve el dato vigente según el tiempo restante de frescura.
2. **Protección ante caídas (15 s):** si Open-Meteo falla, evita repetir peticiones fallidas durante 15 segundos.
3. **Dato reciente en PostgreSQL:** si existe una lectura dentro de la ventana configurada, se reutiliza sin consultar la API externa.
4. **Respaldo histórico (`db_fallback`):** si el proveedor no responde, entrega la última medición guardada junto con su antigüedad y marca `degraded: true` en el tablero.

Mecanismos adicionales de estabilidad:

- **Sin duplicados por ciudad:** un bloqueo transaccional en PostgreSQL impide guardar lecturas repetidas cuando dos pestañas consultan al mismo tiempo.
- **Relleno temporal en caché:** las horas recientes de Open-Meteo para series cortas (`WEATHER_RECENT_HOURS`) o huecos internos mayores a 90 minutos (`WEATHER_SERIES_HOURS`) viven únicamente en Redis y nunca se mezclan con el historial guardado.
- **Notificaciones seguras:** los eventos por WebSocket se emiten solo después de confirmar la escritura en base de datos; si Redis falla, la petición HTTP continúa normalmente.
- **Reintentos selectivos:** solo se reintentan errores temporales de red o servidor (no errores `4xx`), y las tareas periódicas atrasadas vencen para evitar colas acumuladas.
- **Validación de rangos:** temperaturas o humedades fuera de rango físico se descartan como falla del proveedor.

---

## Seguridad

| Aspecto | Implementación |
| --- | --- |
| **Aislamiento de sesiones** | Sesiones automáticas en caché Redis (`django.contrib.sessions`) con cookie `HttpOnly` y `SameSite=Lax`. Cada navegador solo accede y elimina sus propias conversaciones (`Conversation.session_key`). |
| **CSRF** | `CsrfViewMiddleware` activo y aplicado explícitamente sobre las vistas DRF mediante `CsrfProtectedAPIView`, con respuesta JSON uniforme ante rechazos `403`. |
| **Rate limiting** | `AnonRateThrottle` global (`API_RATE_LIMIT`, default `120/min`) y `ScopedRateThrottle` en `POST /api/chat/messages/` (`CHAT_RATE_LIMIT`, default `20/min`). |
| **Cookies y fingerprinting** | Nombres de cookies personalizados (`wd_sid`, `wd_csrf`) y `server_tokens off` en Nginx para ocultar versiones de servidor. |
| **Transporte seguro (prod)** | `DJANGO_SECURE_COOKIES=True` activa `SESSION_COOKIE_SECURE` y `CSRF_COOKIE_SECURE` detrás de HTTPS. |
| **Inyección SQL / XSS / CSV** | Consultas vía ORM (único SQL parametrizado para el advisory lock), renderizado de texto plano en chat, `escapeHtml` en tooltips del mapa, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff` y neutralización de fórmulas CSV (`=`, `+`, `-`, `@`). |
| **WebSockets** | `AllowedHostsOriginValidator` en el router ASGI. |
| **Validación de entrada** | Allow-list de caracteres para ciudades, fechas ISO-8601, máximo 3 ciudades por consulta y límite de 1 MB por petición. |

---

## Asistente IA y guardrails

`assistant/agent.py` utiliza LiteLLM para desacoplar la aplicación del proveedor (`LLM_MODEL`). Las credenciales (`LLM_API_KEY`) permanecen exclusivamente en el backend y nunca se registran ni exponen al cliente.

### Herramientas disponibles (solo lectura)

| Tool | Propósito |
| --- | --- |
| `consultar_clima` | Consulta mediciones guardadas por ciudad/rango o clima actual en vivo (`live_open_meteo`) |
| `consultar_pronostico` | Obtiene el pronóstico horario/diario de Open-Meteo |
| `calcular_estadistica` | Calcula `avg`, `min` y `max` directamente en PostgreSQL |
| `comparar_ciudades` | Compara de 2 a 3 ciudades calculando `avg`, `min` o `max` en PostgreSQL y devuelve el ranking |

### Capas de protección del agente

1. **Prefiltro determinístico:** bloquea sin consumir tokens intentos explícitos de *prompt injection*, extracción de instrucciones o pedidos de código fuente.
2. **Delimitación de entrada:** los mensajes del usuario se envuelven en `<consulta_usuario>` para separarlos de las instrucciones del sistema.
3. **Abstención y límites:** máximo `LLM_MAX_TOOL_ITERATIONS` (4) rondas; si una ronda devuelve 0 filas, el agente responde sin tools para evitar cifras inventadas.
4. **Salida estructurada y filtro final:** en turnos sin tools solicita JSON `{"in_scope", "answer"}` (con fallback ante `BadRequestError`) y `_guard_output` bloquea cualquier fuga de reglas internas o bloques de código.

---

## Origen de los datos (`seed`, tiempo real y `backfill`)

- **Arranque inicial (`manage.py seed_weather`):** siembra 24 horas iniciales cada 5 minutos **únicamente la primera vez** cuando `WeatherData` está vacía (idempotente), para que el historial y los gráficos sean demostrables desde el primer segundo.
- **Datos reales continuos:** a partir del arranque, **todas** las lecturas nuevas (al consultar una ciudad y cada 30 s vía Celery worker), los pronósticos y el relleno de huecos en caché provienen de datos reales de **Open-Meteo**.
- **`manage.py backfill_weather_details`:** completa `feels_like`, `pressure` y `condition` en registros históricos previos usando datos horarios reales de Open-Meteo.

---

## Pruebas y evaluación

```bash
# Backend (182 tests)
docker compose run --rm -e RUN_MIGRATIONS=0 -v "$PWD/backend:/app" backend pytest

# Frontend (122 tests + typecheck)
cd frontend && pnpm test && pnpm exec tsc --noEmit

# End-to-end con Playwright contra el stack levantado
cd frontend && pnpm test:e2e

# Evaluación del agente (9 casos)
docker compose run --rm -e RUN_MIGRATIONS=0 -v "$PWD/backend:/app" backend python eval/score.py
docker compose run --rm -e RUN_MIGRATIONS=0 -e LLM_API_KEY=... -v "$PWD/backend:/app" backend python eval/score.py --live
```

Además, `scripts/verify-nginx-upstream.sh` comprueba que Nginx adopte automáticamente la nueva IP del backend tras recrear el contenedor.

---

## Variables de entorno

Consultar `.env.example` para la lista completa con valores por defecto.

| Variable | Default | Descripción |
| --- | --- | --- |
| `DJANGO_SECURE_COOKIES` | `False` | Activar `True` únicamente en producción detrás de HTTPS |
| `OPEN_METEO_BASE_URL` | `https://api.open-meteo.com/v1/forecast` | Endpoint del proveedor meteorológico |
| `OPEN_METEO_TIMEOUT_SECONDS` | `5` | Timeout por petición a Open-Meteo |
| `WEATHER_FETCH_INTERVAL_SECONDS` | `30` | Intervalo de refresco, TTL de caché y ventana de deduplicación |
| `WEATHER_ERROR_CACHE_TTL_SECONDS` | `15` | Duración del caché negativo ante fallos |
| `WEATHER_TRACKED_CITY_WINDOW_MINUTES` | `10` | Ventana de seguimiento activo por ciudad |
| `WEATHER_SERIES_HOURS` | `24` | Ventana histórica de gráficos y estadísticas |
| `WEATHER_RECENT_HOURS` | `4` | Horas recientes para completar series cortas |
| `LLM_MODEL` | `groq/openai/gpt-oss-20b` | Modelo configurado en LiteLLM |
| `LLM_API_KEY` | vacío | Credencial del proveedor LLM (solo backend) |
| `LLM_MAX_TOOL_ITERATIONS` | `4` | Máximo de rondas de herramientas por turno |
| `API_RATE_LIMIT` | `120/min` | Límite global de peticiones anónimas por IP |
| `CHAT_RATE_LIMIT` | `20/min` | Límite específico para mensajes al asistente |
| `FRONTEND_PORT` | `8080` | Puerto publicado en el host |
| `VITE_ALLOWED_HOSTS` | vacío | Hosts adicionales permitidos en Vite dev |

---

## Metodología y harness

El desarrollo siguió **ODD (*Organic-Driven Development*)** y **RDD (*Receipt-Driven Development*)**, operando sobre dos harnesses distintos e independientes del modelo configurado en runtime (`LLM_MODEL`, por defecto `groq/openai/gpt-oss-20b`):

- **ODD frente a SDD:** a diferencia de **SDD** (*Spec-Driven Development*, que exige una especificación formal completa antes de tocar código incluso en cambios menores), **ODD** adapta el proceso al tamaño real del cambio: las correcciones puntuales se implementan y prueban directo, y solo las entregas grandes generan especificación en `odd/tasks/`, delegación y verificación independiente.
- **RDD:** ninguna tarea se da por terminada de palabra; todo cambio o revisión exige evidencia verificable (salida real de `pytest`, `vitest`, `curl` o `diff`).

### 1. [Gentle Shell](https://github.com/Gentleman-Programming/gentle-shell) (Pi + [Gentle AI](https://github.com/Gentleman-Programming/gentle-ai))

Construyó la base de arquitectura, backend, frontend y tests con el perfil multi-modelo `nan-orq` (proveedor `nan`):

| Rol en el flujo | Modelo |
| --- | --- |
| Sesión principal (arquitectura, decisiones, edición inline) | `nan/deepseek-v4-flash` (razonamiento `high`) |
| Exploración (`gentle-ai-explore`) e implementación delegada (`gentle-ai-worker`) | `nan/qwen3.8-flash` |
| Verificación independiente (`gentle-ai-verify`) | `nan/deepseek-v4-flash` |
| Revisión por ángulos (`risk` / `reliability` & `readability` / `resilience`) | `nan/deepseek-v4-flash` · `nan/glm5.3-flash` · `nan/mimo-v2.6-flash` |
| Revisiones duales a ciegas (*judgment day*) | `nan/deepseek-v4-flash` + `nan/glm5.3-flash` |

Las decisiones, causas raíz y el estado entre sesiones se persistieron en **Engram** (servidor MCP de memoria persistente para agentes que conserva observaciones entre sesiones y resúmenes de contexto).

### 2. Antigravity CLI (`agy`)

Utilizado para iteraciones de UI/UX, diagnóstico en vivo, endurecimiento de seguridad y consolidación en `main`:

| Modelo | Uso |
| --- | --- |
| `Gemini 4 Hydrogen (Medium)` | Iteración principal sobre frontend, gráfico de evolución y guardrails del agente |
| `Gemini 4 Carbon (Medium)` | Rediseño inicial de UI, gráficos y consolidación |

En ambos entornos cada cambio se validó con pruebas automatizadas (`pytest`, `vitest`, `tsc --noEmit`, Playwright) y revisión de seguridad (OWASP Web, API y LLM).

---

## Limitaciones y mejoras futuras

- **Autenticación por sesión anónima:** las conversaciones están aisladas por navegador (`wd_sid`), pero no hay cuentas de usuario con login para sincronizar historial entre distintos dispositivos.
- **Un único grupo WebSocket (`weather`):** con miles de usuarios simultáneos viendo ciudades distintas conviene segmentar por canal (`weather.{city}`).
- **Streaming SSE con validación previa en el chat:** cada consulta corre directo en la petición HTTP (sin cola Celery) emitiendo en vivo qué herramienta se ejecuta (`event: status`); una vez que el último turno del LLM pasa por los guardrails (`in_scope` y `_guard_output`), el backend envía la respuesta en fragmentos (`event: delta`) en lugar de hacer *token-streaming* sin filtrar desde el proveedor.
- **Sin particionado histórico:** a largo plazo con alta retención de `WeatherData`, correspondería particionar por rango de fecha y definir política de retención.
- **Histórico inicial de demostración:** si `WeatherData` arranca vacía, `seed_weather` carga 24 h iniciales una única vez; desde el primer request y en cada ciclo de 30 s del worker, todos los datos guardados y mostrados son reales de Open-Meteo.

---

## Tiempo real invertido

Registro de actividad según los commits del repositorio (6 sesiones entre el 25/11 y el 30/11):

| Fecha | Commits | Foco principal |
| --- | --- | --- |
| 25/11 | 24 | Arquitectura base, backend, agente/tools, frontend, tests y docs iniciales |
| 26/11 | 5 | Estabilización del stack Docker, DNS dinámico en Nginx y pruebas e2e |
| 27/11 | 1 | Ajuste del script de verificación de proxy |
| 28/11 | 5 | Fixes de WebSocket y deduplicación en tiempo real |
| 29/11 | 13 | Mapa interactivo, chat flotante, migración a Open-Meteo y rediseño UI |
| 30/11 | 14+ | Relleno de huecos, mejoras de gráfico/UX, seguridad OWASP/LLM y consolidación en `main` |
