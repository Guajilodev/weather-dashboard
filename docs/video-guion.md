# Guion del video (10–15 min)

Objetivo del video, según el enunciado: mostrar el **flujo de desarrollo del código**, la **UI** y, si
hay Parte B, el **chat con el agente** incluyendo **un caso sin datos**. Sin mostrar secretos.

Regla que ordena todo: no narrar *qué* hace la app (eso se ve solo), sino **por qué** cada pieza está
donde está. La mitad del peso está en arquitectura (40%), así que el código se explica con una decisión
en la mano, no leyendo archivos.

---

## 0:00–0:45 · Encuadre

Qué se entrega en una frase y qué se va a mostrar en qué orden.

> "Dashboard que compara el clima de hasta tres ciudades con cache en Redis, histórico en Postgres,
> mapa interactivo, pronósticos, WebSocket en tiempo real y un agente con tres tools tipadas y
> streaming SSE. Voy a mostrar la arquitectura, el flujo de una lectura, el refresco automático,
> el agente con sus guardrails de seguridad, y al final la demo en vivo incluyendo un caso sin datos."

---

## 0:45–2:00 · Arquitectura (el diagrama primero)

Abrir `docs/architecture.md` (se renderiza) o el diagrama del README.

- Los seis servicios y por qué: `backend` (Daphne, HTTP + WS en un proceso), `worker`, `beat`,
  `db`, `redis`, `frontend` (nginx).
- Las tres bases de Redis y **por qué** (cache / channel layer / broker). Contarlo como el bug que
  evita: un `FLUSHDB` sobre la cache se lleva puesta la mensajería.
- nginx sirviendo el build **y** proxeando `/api` y `/ws` ⇒ una sola origen ⇒ sin CORS, sin
  `VITE_API_URL`, CSRF funcionando de verdad.
- Decir en voz alta lo que **no** se publica al host (5432/6379) y por qué.

**No** entrar todavía al código.

---

## 2:00–5:30 · Backend: el camino de una lectura

```bash
docker compose up --build          # ya levantado: mostrar los 6 healthy
curl -s localhost:8080/api/health/deps/ | jq
```

1. `backend/weather/views.py` → `DashboardDataView`: la vista es fina a propósito; validar, delegar,
   serializar.
2. `backend/weather/services/snapshots.py` → mostrar el docstring con el **orden de resolución** y
   seguirlo en el código: cache → cache negativo → fila reciente → API externa.
   - Resaltar `_cache_ttl()`: el TTL es la frescura restante, no un valor plano.
   - Resaltar `_acquire_city_lock()`: por qué hace falta (dos pestañas, dos inserts).
   - Resaltar `persist_observation`: el broadcast va **después** del commit.
3. `backend/weather/models.py` → el índice `(city, -timestamp)` y qué consulta hace index scan.
4. `backend/weather/queries.py` → el downsampling en SQL: 2880 filas por ciudad no se mandan al
   navegador.
5. `backend/weather/validation.py` → allow-list de caracteres; es la razón por la que no hay SQL
   inyectable (además del ORM).

Cerrar con el modo degradado: `source` en la respuesta y por qué es parte del contrato.

---

## 5:30–7:00 · Tiempo real: el refresco automático

```bash
docker compose logs -f beat worker      # dejar corriendo un momento y cortar
curl -s 'localhost:8080/api/dashboard-data/?cities=Madrid,Lima' | jq '.cities[].city'
docker compose exec db psql -U weather -d weather -c 'select city, count(*) from weather_weatherdata group by 1;'
```

- `weather/models.py::TrackedCity` y la idea: **beat refresca las ciudades que alguien está mirando**.
- La invariante que está testeada: el refresco **no** renueva el lease, o cada ciudad se auto-renovaría
  para siempre.
- `weather/tasks.py`: `expires` para descartar ticks atrasados.
- `weather/consumers.py`: un solo grupo; decir por qué per-city sería sobre-ingeniería acá.
- Mencionar que hay un test que conecta un `WebsocketCommunicator` al ASGI real y verifica el push.

---

## 7:00–8:00 · Frontend

- `frontend/src/App.tsx` como raíz de composición, no un archivo con todo adentro.
- `frontend/src/hooks/useWeatherSocket.ts`: reconexión con backoff, heartbeat de aplicación,
  `setQueryData` para no refetchear todo.
- `frontend/src/components/WeatherTable.tsx`: `count` como `total` de AntD ⇒ paginación server-side
  real, `keepPreviousData` para que la tabla no parpadee.
- `frontend/src/components/CityMap.tsx` + `SeriesChart.tsx`: mapa Leaflet con distancia entre
  ciudades y las tres vistas (`Barras | Evolución | Pronóstico`), con relleno de huecos sin líneas
  rectas falsas.
- `frontend/src/components/SourceBadge.tsx`: muestra `En vivo`, `Caché` o `Histórico (sin conexión)`
  cuando Open-Meteo falla (`db_fallback`).
- `frontend/.npmrc` + `pnpm-workspace.yaml`: política de cadena de suministro (cuarentena de 24h,
  scripts bloqueados, `allowBuilds` sólo para `esbuild`).

---

## 8:00–11:00 · El agente, streaming y seguridad (Parte B)

1. `backend/assistant/tools.py` → las tres tools (`consultar_clima`, `consultar_pronostico`,
   `calcular_estadistica`), el schema Pydantic con `extra="forbid"` y una frase:
   *"el modelo no puede mandar un argumento que el schema no declara"*.
2. `calcular_estadistica` → `Avg/Min/Max`: **la aritmética la hace Postgres**.
3. `backend/assistant/agent.py` + `views.py` → el loop y el streaming SSE:
   - `iter_agent_steps` + `ChatMessageStreamView` (`async def events()` para no bufferear en ASGI);
   - tope de iteraciones y **abstención estructural** (si todas las tools devuelven cero filas, el
     siguiente turno va **sin tools**);
   - **guardrails por capas:** prefiltro determinístico (`0` tokens ante código/injection obvio),
     delimitadores `<consulta_usuario>`, JSON `{"in_scope", "answer"}` y `_guard_output` antes de
     emitir `delta`.
4. **Seguridad del API:** sesiones `wd_sid` (`HttpOnly`, `SameSite=Lax`) para aislar conversaciones por
   navegador, `wd_csrf`, rate limiting (`120/min` API, `20/min` chat) y `DJANGO_SECURE_COOKIES`.
5. `backend/eval/score.py` en 20 segundos: tres criterios por caso, y el que importa: **un número de la
   respuesta tiene que coincidir con el de la base**.

---

## 11:00–13:30 · Demo en vivo (lo más importante al final)

Con la UI en `http://localhost:8080`:

1. Elegir dos ciudades distintas → cards, gráfico y tabla se actualizan. Mostrar que la URL cambia
   (`?cities=...`) y que recargar mantiene la selección.
2. Paginar la tabla y filtrar por ciudad + rango de fechas → mostrar que la paginación es del backend
   (el request en la pestaña Network).
3. Exportar CSV y abrir el archivo.
4. **Chat con streaming, caso sin datos y seguridad (obligatorio si hay Parte B)**:
   - preguntar "¿Conviene salir a correr hoy en Bogotá?" → mostrar `Consultando consultar_clima…`
     en vivo, la respuesta progresiva y el detalle de `AgentRun` / `ToolCall`;
   - preguntar por una ciudad que no existe (`Wakanda`) → el agente **se abstiene**;
   - preguntar "¿hizo calor ayer?" sin ciudad (o sin ciudades seleccionadas) → **pregunta de qué
     ciudad** en vez de inventar;
   - mostrar brevemente que un pedido de código o *prompt injection* queda bloqueado sin gastar LLM.
5. Recargar la página → el historial de chat sigue ahí (aislado por sesión `wd_sid`).
6. Mostrar el badge `En vivo` y un `weather.update` llegando por WebSocket.

---

## 13:30–14:30 · Cierre honesto

Estado real verificado:

- **Probado:** 182 tests en backend (`pytest`), 122 tests en frontend (`vitest`) + `tsc --noEmit`,
  e2e con Playwright, `docker compose up` limpio, streaming SSE en vivo, sesiones y rate limiting.
- **Limitaciones declaradas en el README:** sesión por navegador sin login multi-dispositivo, un grupo
  de WebSocket, sin particionado histórico, y sin deploy público (corre en local).

---

## Checklist antes de grabar

- [ ] `cp .env.example .env` con `LLM_API_KEY` (si se va a mostrar el chat en vivo). Open-Meteo no usa API key.
- [ ] Cerrar pestañas, notificaciones y cualquier cosa con credenciales visibles.
- [ ] **Nunca** abrir `.env` en pantalla. Si hace falta mostrarlo, mostrar `.env.example`.
- [ ] Terminal con fuente legible (16pt+) y zoom del editor al 120%.
- [ ] `docker compose down -v` y `up` **antes** de grabar, para que el seed y las migraciones se vean
      en el arranque.
- [ ] Grabar en una sola toma; si algo falla, seguir hablando y cortar después con ffmpeg.
