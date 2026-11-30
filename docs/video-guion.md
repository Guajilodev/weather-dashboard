# Guion del video (10–15 min)

Objetivo del video, según el enunciado: mostrar el **flujo de desarrollo del código**, la **UI** y, si
hay Parte B, el **chat con el agente** incluyendo **un caso sin datos**. Sin mostrar secretos.

Regla que ordena todo: no narrar *qué* hace la app (eso se ve solo), sino **por qué** cada pieza está
donde está. La mitad del peso está en arquitectura (40%), así que el código se explica con una decisión
en la mano, no leyendo archivos.

---

## 0:00–0:45 · Encuadre

Qué se entrega en una frase y qué se va a mostrar en qué orden.

> "Dashboard que compara el clima de dos ciudades con cache, histórico en Postgres, WebSocket en
> tiempo real y un agente con dos tools tipadas sobre ese histórico. Voy a mostrar el flujo de una
> petición, el de un refresco automático, el del agente, y al final la demo en vivo con el caso donde
> el agente se abstiene."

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
- `frontend/src/components/SourceBadge.tsx`: la frase "Histórico (sin API key)" vs "proveedor caído".
  **Decir el criterio**: `db_fallback` no distingue esos dos casos; la distinción se hace donde alguien
  puede actuar.
- `frontend/.npmrc` + `pnpm-workspace.yaml`: la política de cadena de suministro. Vale 20 segundos y
  muestra criterio: cuarentena de 24h, scripts bloqueados, `allowBuilds` sólo para `esbuild`.

---

## 8:00–11:00 · El agente y las tools (Parte B)

1. `backend/assistant/tools.py` → las dos tools, el schema Pydantic con `extra="forbid"` y una frase:
   *"el modelo no puede mandar un argumento que el schema no declara"*.
2. `calcular_estadistica` → `Avg/Min/Max`: **la aritmética la hace Postgres**. Señalar el comentario.
3. `backend/assistant/agent.py` → el loop:
   - tope de iteraciones;
   - **abstención estructural**: si todas las tools devuelven cero filas, el siguiente turno va **sin
     tools**. "Un prompt se puede ignorar; un turno sin tools no puede fabricar el resultado de una
     tool que no llamó."
   - errores: se persiste sólo el nombre de la clase, porque los errores de proveedor repiten headers.
4. `backend/assistant/views.py` + modelos: `AgentRun` y `ToolCall` = el registro de evidencia.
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
4. **Caso sin datos (obligatorio si hay Parte B)**:
   - preguntar por el clima en una ciudad que no existe → el agente **se abstiene** y lo dice;
   - preguntar "¿hizo calor ayer?" sin ciudad → **pregunta de qué ciudad** en vez de elegir una;
   - abrir el disclosure de tools de una respuesta buena y mostrar ciudad, filtros, `result_count`.
5. Recargar la página → el historial de chat sigue ahí.
6. (Si hay API key) mostrar el badge `live` y un `weather.update` llegando solo.

---

## 13:30–14:30 · Cierre honesto

Tabla de qué está probado y qué no, sin maquillar:

- **Probado**: 58 tests, `docker compose up` limpio, endpoints con curl, build de pnpm, broadcast
  desde el contenedor, eval set en dry-run.
- **Pendiente**: confirmación visual en navegador de la UI del chat; eval set en `--live` (requiere
  API key); el video en sí.
- Limitaciones ya declaradas en el README: sin auth (lo pide el enunciado), un grupo de WS, sin
  particionado, sin streaming del agente.

---

## Checklist antes de grabar

- [ ] `cp env.example .env` con `LLM_API_KEY` (si se van a mostrar en vivo). Open-Meteo no usa API key.
- [ ] Cerrar pestañas, notificaciones y cualquier cosa con credenciales visibles.
- [ ] **Nunca** abrir `.env` en pantalla. Si hace falta mostrarlo, mostrar `env.example`.
- [ ] Terminal con fuente legible (16pt+) y zoom del editor al 120%.
- [ ] `docker compose down -v` y `up` **antes** de grabar, para que el seed y las migraciones se vean
      en el arranque.
- [ ] Grabar en una sola toma; si algo falla, seguir hablando y cortar después con ffmpeg.
