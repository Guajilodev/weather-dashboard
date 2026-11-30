# Weather Dashboard · Prueba Técnica Advanced Developer 1

Dashboard full stack que compara el clima de dos ciudades con cache Redis, histórico en
PostgreSQL, actualización en tiempo real por WebSocket y un chat con agente sobre el histórico
usando tools tipadas.

**Parte A completa + Parte B (bonus).** Todo se levanta con un comando.

```bash
cp .env.example .env      # opcional: sin .env también levanta
docker compose up --build
```

| Servicio | URL |
| --- | --- |
| Dashboard | http://localhost:8080 |
| API | http://localhost:8080/api/ |
| WebSocket | ws://localhost:8080/ws/weather/ |
| Backend directo (debug) | http://localhost:8000/api/health/ |

Sin `.env` la aplicación levanta igual: el proveedor de clima (Open-Meteo) **no usa API key**.
Si el servicio está caído, usa el histórico en base de datos y lo reporta como
`source="db_fallback"`. Para el chat, `LLM_API_KEY`.

---

## Verificación rápida

```bash
curl -s localhost:8080/api/health/deps/ | jq        # postgres, redis, provider, pipeline
curl -s 'localhost:8080/api/cities/' | jq
curl -s 'localhost:8080/api/weather/?city=Madrid&page=1&page_size=3' | jq '.count, .next'
curl -s 'localhost:8080/api/dashboard-data/?cities=Madrid,Lima' | jq '.cities[].current.source'
curl -s -o /dev/null -D- 'localhost:8080/api/weather/export/?city=Madrid' | grep -i content-disposition
```

---

## Arquitectura

```
                        ┌───────────────────────────────────────────┐
   Navegador            │  frontend (nginx)                         │
   ──────────▶          │  · sirve el build de Vite                 │
                        │  · proxy /api/*  ──▶ backend:8000         │
                        │  · proxy /ws/*   ──▶ backend:8000 (WS)    │
                        └───────────────────┬───────────────────────┘
                                            │  misma origen ⇒ sin CORS
                        ┌───────────────────▼───────────────────────┐
                        │  backend (Daphne, ASGI)                   │
                        │  Django 6 · DRF · Channels 4              │
                        │                                           │
                        │  weather/services/snapshots.py  ← orquesta│
                        │  weather/queries.py             ← agrega  │
                        │  weather/consumers.py           ← WS      │
                        │  assistant/agent.py + tools.py  ← Parte B │
                        └───────┬───────────────┬───────────────────┘
                                │               │
                     ┌──────────▼─────┐  ┌──────▼─────────┐
                     │ redis          │  │ postgres       │
                     │ db0 cache      │  │ histórico      │
                     │ db1 channels   │  │ chat + runs    │
                     │ db2 celery     │  │                │
                     └──────────▲─────┘  └──────▲─────────┘
                                │               │
                     ┌──────────┴───────────────┴─────────┐
                     │  worker + beat (Celery)            │
                     │  refresca ciudades observadas c/30s│
                     └────────────────┬───────────────────┘
                                      │
                                Open-Meteo API
```

### Flujo de una lectura del dashboard

1. El navegador pide `GET /api/dashboard-data/?cities=Madrid,Lima` a nginx (una sola llamada).
2. Django marca ambas ciudades en `TrackedCity` — **esto es lo que habilita el tiempo real**.
3. Por cada ciudad resuelve el snapshot: cache Redis → fila reciente en DB → API externa.
4. Agrega y downsamplea la serie en SQL (`bucket = ventana/180`) y devuelve todo junto.
5. En paralelo, cada 30s Celery beat refresca las ciudades marcadas, inserta filas nuevas y las
   emite por el grupo `weather`; el WebSocket las empuja a todas las pestañas abiertas.

---

## Decisiones y trade-offs

Cada decisión con su alternativa descartada, porque el *por qué* es lo que se evalúa.

### D1 · El "tiempo real" lo genera el servidor, no el navegador

`TrackedCity` guarda la última vez que alguien pidió una ciudad. Beat refresca cada 30s las
ciudades pedidas en los últimos 10 minutos y emite el evento.

**Por qué:** la alternativa barata es que el WebSocket *ecoe* lo que el propio request del usuario
acaba de traer. Eso es un WebSocket decorativo: se detecta en treinta segundos y no demuestra nada.
**Trade-off:** dos servicios más (worker y beat) y una tabla extra. El `last_requested_at` funciona
además como política de poda: la ciudad que nadie mira deja de consumir cuota de API sin ningún job
de limpieza.

Regla que sostiene el sistema (y que está testeada): **el refresco de beat nunca renueva el lease**.
Si lo hiciera, cada ciudad se auto-renovaría para siempre.

### D2 · Una sola ventana temporal para todo

`WEATHER_FETCH_INTERVAL_SECONDS` (30s) es a la vez TTL de cache, ventana de dedupe de inserts e
intervalo de beat.

**Por qué:** tres perillas separadas se desincronizan. Con TTL menor que el intervalo, la cache
siempre vence antes de que llegue el dato nuevo; con TTL mayor, el dashboard muestra datos que ya
deberían haber sido reemplazados.

### D3 · Redis con tres keyspaces separados

`db0` cache, `db1` channel layer de Channels, `db2` broker Celery.

**Por qué:** compartir `db0` entre cache y channel layer es un bug silencioso: cualquier script de
limpieza de cache con `KEYS`/`FLUSHDB` se lleva puesta la mensajería de los WebSockets.

### D4 · Misma origen vía nginx, sin CORS

nginx sirve el build y proxya `/api` y `/ws` al backend.

**Consecuencias:** cero configuración de CORS, cero `django-cors-headers`, cero `VITE_API_URL`
(el frontend nunca hardcodea `localhost:8000`), y CSRF real funcionando con el header `Origin`
verdadero en vez de desactivado.

**Detalle que no es obvio:** un host literal en `proxy_pass` se resuelve *una sola vez*, al arrancar
nginx. Si el contenedor del backend se recrea (rebuild, reinicio del daemon, volver de una
suspensión) toma otra IP y nginx seguiría pegándole a la vieja: `502` en todo `/api` y `/ws` hasta
reiniciar el frontend. Por eso `nginx.conf` declara `resolver 127.0.0.11` (el DNS interno de Docker)
y nombra al upstream por variable, así el nombre se re-resuelve por request y una IP nueva se adopta
sola.

### D5 · El modo degradado es visible, no silencioso

Toda respuesta lleva `source`:

| `source` | Significado | Qué muestra la UI |
| --- | --- | --- |
| `live` | Se acaba de consultar la API externa | badge verde |
| `cache` | Cache Redis o fila dentro de la ventana | badge neutro |
| `db_fallback` | El proveedor falló (Open-Meteo no requiere key) | badge ámbar + edad del dato |

`/api/dashboard-data/` trae además `degraded: true` cuando alguna ciudad se sirve con
`db_fallback`: hoy eso sólo puede significar "el proveedor no respondió", no "falta una key".

**Por qué:** un fallback que no se ve no es resiliencia, es un bug esperando a que alguien
descubra que los números están viejos.

### D6 · Una llamada compuesta en vez de cuatro endpoints

`/api/dashboard-data/` devuelve las dos ciudades, la serie y los agregados juntos.

**Trade-off:** menos granular, y no se puede cachear por ciudad en HTTP. Para este tamaño gana:
cuatro llamadas significan cuatro oportunidades de mostrar números inconsistentes entre paneles.

### D7 · Downsampling en SQL

24h con datos cada 30s son ~2880 filas por ciudad. La serie se agrupa en Postgres con
`bucket = epoch / (ventana/180)` y se promedia por bucket.

**Por qué:** mandar 5760 puntos al navegador para dibujar una línea que Recharts va a diezmar no
es una decisión de diseño, es un desperdicio de ancho de banda y de tiempo de parseo.

### D8 · Serialización explícita

`Decimal` → `float` en serializers, timestamps ISO-8601 con sufijo `Z`.

**Por qué:** DRF serializa `Decimal` como string por defecto. Sin esto, el gráfico recibe
`"24.10"` y las cuentas del cliente se rompen en silencio.

### D9 · Sin panel de admin ni archivos estáticos

La API es JSON puro (`DEFAULT_RENDERER_CLASSES = [JSONRenderer]`) y no hay `django.contrib.admin`.

**Por qué:** el cliente es React. Un admin implica una historia de estáticos que no aporta nada
acá y suma superficie. La contra (no hay UI para editar datos a mano) se acepta: el histórico es
append-only por diseño.

### D10 · `db` y `redis` no publican puertos al host

**Por qué:** publicar 5432/6379 choca con cualquier instancia local y rompe la promesa de "un
comando y funciona". Se inspeccionan con `docker compose exec`.

### D11 · pnpm con política de cadena de suministro, no npm

El frontend se instala y se construye con **pnpm 11.22.0**, fijado en el campo `packageManager` de
`package.json` y resuelto por Corepack tanto en la máquina de desarrollo como en la imagen Docker.
La razón no es velocidad de instalación, es superficie de ataque:

| Aspecto | npm | pnpm (como está configurado acá) |
| --- | --- | --- |
| Resolución de dependencias | aplana todo en `node_modules` | aislada: una dependencia no puede importar un paquete que no declaró (*phantom dependencies*) |
| Scripts de ciclo de vida | el `postinstall` de cualquier transitiva corre solo, con tus permisos | bloqueados por defecto; **sólo `esbuild`** está aprobado explícitamente en `pnpm-workspace.yaml` |
| Paquete recién publicado | se instala al instante | ventana de cuarentena de 24h (`minimum-release-age`), que es el intervalo típico entre el compromiso de una cuenta de mantenedor y su detección |
| Lockfile vs `package.json` | `npm install` resuelve y reescribe | `frozen-lockfile=true`: **falla** en vez de resolver versiones nuevas que nadie revisó |
| Verificación | — | cada instalación valida las políticas (`Lockfile passes supply-chain policies`) |

Las dos excepciones están versionadas para que se vean en el diff, que es el punto: una excepción
escondida es una excepción que nadie audita.

```
frontend/.npmrc               política: cuarentena, frozen lockfile, sin hoisting, sin scripts libres
frontend/pnpm-workspace.yaml  excepciones: allowBuilds { esbuild } + un pin de @types/react
frontend/pnpm-lock.yaml       lockfile con integridad
```

Verificado: `pnpm install --frozen-lockfile` limpio desde cero, `pnpm run build` y la imagen Docker
de `node:24-alpine` con Corepack. Sin `package-lock.json` en el repo.

---

## Modelo de datos

```python
class WeatherData(models.Model):
    city        = models.CharField(max_length=80, db_index=True)
    temperature = models.DecimalField(max_digits=5, decimal_places=2)
    humidity    = models.SmallIntegerField()          # 0..100, CHECK en la DB
    wind_speed  = models.DecimalField(max_digits=5, decimal_places=2)
    timestamp   = models.DateTimeField(default=timezone.now, db_index=True)
```

Índice compuesto `(city, timestamp DESC)`: convierte las dos consultas calientes —"última fila de
esta ciudad" y "histórico paginado de esta ciudad"— en index scans en vez de sequential scans.
Es literalmente lo que hace que "consultas eficientes" y "paginación" sean verdad.

`TrackedCity(city unique, last_requested_at)`: las ciudades que el dashboard está mirando.

Parte B: `Conversation`, `Message`, `AgentRun`, `ToolCall`.

---

## API

| Método | Ruta | Notas |
| --- | --- | --- |
| GET | `/api/weather/?city=&from=&to=&page=&page_size=` | `{count, next, previous, results}`. `count` es el `total` de AntD Table. `page_size` máximo 100 |
| GET | `/api/weather/export/?city=&from=&to=` | CSV en streaming, `Content-Disposition: attachment` |
| GET | `/api/dashboard-data/?cities=A,B` | Compuesto: `current`, `forecast`, `stats`, `series` (con puntos `estimated`), `degraded` |
| GET | `/api/cities/` | Selector de ciudades (distinct de la DB ∪ tracked) |
| GET | `/api/health/deps/` | Estado de Postgres, Redis, configuración del proveedor y pipeline |
| GET | `/api/health/` | Liveness sin dependencias (lo usa el healthcheck de Docker) |
| GET | `/api/csrf/` | Entrega la cookie CSRF antes del primer POST |
| WS | `/ws/weather/` | Grupo `weather`; evento `weather.update` |
| GET/POST | `/api/chat/conversations/` | Listar / crear conversación |
| GET/DELETE | `/api/chat/conversations/<id>/` | Historial completo con runs y tool calls |
| POST | `/api/chat/messages/` | `{conversation_id?, content}` → respuesta + evidencia |

**Errores:** todos con la misma forma, `{"error": {"status": N, "detail": ...}}`, normalizada en
`config/exceptions.py`. El cliente React tiene un solo camino de renderizado de errores.

---

## Resiliencia

Cuatro capas, en orden:

1. **Cache Redis** (`snapshot:{city}`, TTL = frescura restante del dato, no un TTL plano).
2. **Cache negativo** (`error:{city}`, 15s): si el proveedor está caído, no se lo
   martilla una vez por request. El test lo verifica contando llamadas al proveedor.
3. **Fila reciente en DB** (< ventana): se sirve sin llamar a la API.
4. **Fallback a la última fila conocida**, marcada `db_fallback` con `age_seconds`.

Detalles que evitan bugs concretos:

- **Dedupe por ciudad** con lock de asesoría transaccional (`pg_advisory_xact_lock(hashtext(city))`,
  sentencia fija con parámetro ligado). Sin esto, dos pestañas simultáneas insertan dos filas.
- **Los puntos estimados (últimas 4 horas) viven sólo en Redis**: completan la serie del gráfico
  cuando una ciudad tiene menos de dos observaciones en la ventana, y nunca se insertan en `WeatherData`.
- **El broadcast ocurre después del commit**: una fila que hace rollback nunca se anuncia.
- **El fan-out es fire-and-forget**: si Redis se cae, se loguea y el request sigue. La fila ya está
  persistida y el cliente se recupera por REST.
- **`expires` = 2× intervalo en beat**: un tick que llega tarde se descarta en vez de acumular cola.
- **Un reintento, sólo para fallas transitorias**: reintentar un 401, un 404 o un 429 empeora las cosas.
- **Payload del proveedor validado**: temperatura fuera de rango o humedad imposible se tratan como
  caída, no se coercionan a un número creíble.

---

## Seguridad (sin autenticación, según el enunciado)

| Vector | Mitigación |
| --- | --- |
| SQL injection | **ORM exclusivamente**. No hay una sola consulta concatenada; el único SQL crudo es el lock de asesoría, con sentencia fija y parámetro ligado |
| XSS | React escapa por defecto; no se usa `dangerouslySetInnerHTML`; `X-Content-Type-Options: nosniff` y `X-Frame-Options: DENY` en nginx |
| CSRF | `CsrfViewMiddleware` activo, cookie + `X-CSRFToken`, y **enforzado explícitamente en la API** vía `config/api.py` (ver nota abajo) |
| CSV injection | Las celdas que empiezan con `=`, `+`, `-`, `@` se prefijan con `'` antes de escribirlas |
| Cross-site WebSocket hijacking | `AllowedHostsOriginValidator` en el consumer |
| Input validation | Ciudad con allow-list de caracteres (`^[A-Za-zÀ-ÿ0-9\s.'-]{2,80}$`), fechas ISO-8601, `page_size` tope 100, máximo 3 ciudades, body limitado a 1 MB |
| Secretos | Sólo en el backend. `.env.example` sin valores reales. En errores del LLM se persiste **sólo el nombre de la clase** de la excepción: los errores de proveedor pueden repetir headers, y ahí va la API key |

### Nota sobre CSRF: el middleware no alcanza con DRF

`APIView.as_view()` envuelve cada vista con `csrf_exempt`, y DRF sólo aplica CSRF a través de
`SessionAuthentication`. Como este proyecto no tiene autenticación
(`DEFAULT_AUTHENTICATION_CLASSES = []`), `CsrfViewMiddleware` **nunca corría sobre la API**: un
`POST` sin token respondía `201`.

Por eso todas las vistas heredan de `CsrfProtectedAPIView` (`config/api.py`), que reaplica
`csrf_protect` sobre `dispatch`. Los rechazos los renderiza `config/views.py::csrf_failure` vía
`CSRF_FAILURE_VIEW`, para que un 403 mantenga el mismo envelope JSON que el resto de los errores.

Sin autenticación no hay credencial ambiente que secuestrar, así que esto es defensa en profundidad
y no el cierre de un agujero abierto: es barato, el cliente ya manda el token, y el día que se agregue
autenticación la protección ya está puesta. Hay tests que lo fijan con
`Client(enforce_csrf_checks=True)` — el cliente de test de Django por defecto **no** valida CSRF, y
así es como una protección ausente sobrevive a una suite en verde.

---

## Datos de seed: son sintéticos, y está dicho

`manage.py seed_weather` genera 24h de histórico determinista (cada 5 minutos por ciudad), con
`feels_like`, `pressure` y `condition` completados, para que el dashboard sea demostrable sin
costear ninguna API. Es idempotente: no hace nada si la tabla tiene filas, así
que `docker compose up` puede llamarlo en cada arranque.

**Estas filas no son mediciones.** Las genera este comando y ningún otro camino del sistema produce
filas así: las reales vienen del proveedor a través de `weather/services`.

Para pasar los campos nuevos a valores reales sobre filas ya existentes existe
`manage.py backfill_weather_details`: lee las horas reales de Open-Meteo
(`apparent_temperature`, `pressure_msl`, `weather_code`) y empareja cada fila con la hora más
cercana, sin tocar timestamps ni crear filas. La migración que agrega las columnas es offline por
diseño — nunca hace llamadas de red.

---

## Agente y tools (Parte B)

### LiteLLM, sin vendor lock-in

`assistant/agent.py` llama a `litellm.completion(model=settings.LLM_MODEL, ...)`. Cambiar de
proveedor es cambiar una línea del entorno, sin tocar código:

```env
LLM_MODEL=groq/openai/gpt-oss-20b          # modelo usado por defecto
# LLM_MODEL=groq/openai/gpt-oss-20b
# LLM_MODEL=openai/gpt-4o-mini
# LLM_MODEL=anthropic/claude-3-5-haiku-20241022
# LLM_MODEL=ollama/llama3.1                # local, sin key
```

Las credenciales viven sólo en el proceso backend. Ollama no requiere key; el resto sí.

**Un detalle que costó encontrar:** los Gemini 3.x **no aceptan `temperature`**, y LiteLLM
rechaza la llamada entera (`UnsupportedParamsError`) en vez de ignorar el parámetro. La
solución es `drop_params=True` en la llamada —el código declara la intención y LiteLLM
descarta lo que el proveedor elegido no soporta— en vez de borrar `temperature`, que sí
aplican OpenAI, Groq, Anthropic y Ollama. Con el modelo mal elegido o sin `drop_params`, el
agente devuelve `llm_error` en **todas** las preguntas.

### Las tools

| Tool | Argumentos (validados con Pydantic, `extra="forbid"`) | Devuelve |
| --- | --- | --- |
| `consultar_clima` | `city?`, `date_from?`, `date_to?`, `limit` (1..50) | filas reales con id, más `total_matching` |
| `calcular_estadistica` | `city`, `metric` ∈ temp/humidity/wind, `aggregation` ∈ avg/min/max, fechas | el valor, la unidad y `samples` |

Lo que las hace defendibles:

- **Sin SQL arbitrario, sin shell, sin URLs libres.** Una tool sólo puede leer `WeatherData`.
- **Argumentos validados**: un campo no declarado (`{"sql": "DROP TABLE ..."}`) se rechaza; el test
  lo cubre.
- **La aritmética es de Postgres**: `Avg`/`Min`/`Max`. El modelo lee un número, nunca lo calcula.
- **Evidencia en el resultado**: filtros aplicados y cantidad de filas. Es lo que permite citar la
  fuente en vez de afirmar.

### Abstención forzada por el loop, no por el prompt

Si todas las tools de una ronda devuelven cero filas, el siguiente turno del modelo es **sin tools**
y con una instrucción explícita de no inventar. Un prompt se puede ignorar; un turno sin tools no
puede fabricar el resultado de una tool que no llamó.

Si falta un argumento imprescindible (la ciudad), el loop fuerza un turno de aclaración: el agente
pregunta, no elige una ciudad por defecto.

Además: máximo `LLM_MAX_TOOL_ITERATIONS` rondas (4). Al agotarse, un último turno de texto con lo
ya confirmado, marcado `iteration_limit` en vez de inventar.

### Trazabilidad

Cada respuesta guarda `AgentRun` (modelo, estado, iteraciones, latencia) y un `ToolCall` por
invocación (nombre, argumentos, resumen saneado del resultado, conteo, latencia). El frontend muestra
qué tools se llamaron; el historial sobrevive al recargar porque vive en Postgres, no en el estado del
componente.

---

## Metodología (cómo se construyó)

El proyecto se desarrolló con un harness de agentes sobre un flujo de trabajo explícito, no con prompts
sueltos. Lo que quedó en el repositorio como evidencia:

- **Spec antes que código.** `odd/tasks/weather-dashboard.md` es el documento que se escribió primero:
  los requisitos del enunciado citados **textualmente** como `S1…Sn`, una lista de tareas con su ruta de
  verificación, y un `Log` (`L1…L24`) donde cada defecto encontrado y cada decisión tomada quedó con su
  motivo. `L1` es el pedido original, sin editar.
- **Handoff por referencia.** Cada unidad de trabajo se delegó nombrando documento, tarea y specs
  (`Spec: …, T3, S4-S5`), no parafraseando el requisito: el que implementaba leía la fuente, no mi versión
  de la fuente.
- **Tres capas de verificación, ninguna opcional:** `pytest` sobre API, servicio y tools; `vitest` sobre
  lógica y markup; `Playwright` contra el stack real, nginx incluido. La tercera existe porque las otras
  dos no pueden ver ni el paginado contra el backend, ni el CSRF desde un navegador de verdad, ni un
  overflow a 360 px.
- **Revisión nativa por riesgo.** Los candidatos de riesgo alto pasaron por una revisión automática
  independiente antes de darse por buenos. En un caso esa revisión **rechazó el candidato por tamaño de
  contexto** (14 commits, 13.586 líneas) y el trabajo se re-cortó en unidades revisables (`L24`); en otro
  aprobó el fix del proxy con dos observaciones no bloqueantes, que quedaron como trabajo posterior y no
  como excusa para re-revisar lo ya aprobado.
- **Decisiones escritas en el momento.** D1–D11 tienen su alternativa descartada al lado. No se
  reconstruyeron al final: se escribieron cuando la decisión estaba caliente.
- **Límites declarados.** Lo que no se verificó está dicho como tal: `L20` registra qué quedó sin
  observar en vivo y por qué.

El modelo que usa la **aplicación** (LiteLLM + `LLM_MODEL`) es independiente del harness: cambiar de
proveedor no toca el código del agente ni el de este repositorio.

---

## Tests y eval set

```bash
# backend: 62 tests
docker compose run --rm -e RUN_MIGRATIONS=0 -v "$PWD/backend:/app" backend pytest

# frontend: 64 tests (Node, sin navegador)
cd frontend && pnpm test

# navegador real: 34 tests (17 × Firefox + Chromium) contra el stack levantado
cd frontend && pnpm test:e2e
```

Un chequeo más, que no es un test de la aplicación sino de la infraestructura:
`scripts/verify-nginx-upstream.sh` le entrega la IP del backend a un contenedor señuelo, recrea el backend
para forzarlo a una dirección nueva, y verifica que nginx la adopta **sin reiniciarse** — el defecto que
dejaba `/api` en `502` después de cada recreación. Recrea el contenedor del backend: no es apto para CI,
es para correrlo después de tocar el proxy.

Backend --- cubren, entre otras cosas: el contrato `count`/`next` de la paginación, el tope de
`page_size`, la validación de ciudad, el fallback a DB, el cache negativo (contando llamadas al
proveedor), la ventana de dedupe, que el beat **no** renueve el lease, que un insert se emita por
WebSocket a un cliente conectado contra el ASGI real, las garantías de las tools, y que el POST de
chat rechace un pedido sin token CSRF ---con `Client(enforce_csrf_checks=True)`, porque el cliente de
test de Django no valida CSRF por defecto.

Frontend --- vitest, sin navegador: reconciliación de mensajes, reglas de 2000 caracteres, namespacing
de las claves de cache, los siete estados de un run, la allowlist y deny-list de argumentos de tools
(el límite que mantiene credenciales fuera de la pantalla), y markup renderizado con
`react-dom/server` para cada estado.

Navegador --- Playwright sobre Firefox y Chromium contra el stack real (nginx incluido): que la tabla
pagine **contra el backend** (observando el request `page=2`), que el filtro viaje en la query, que el
link de CSV lleve los filtros activos, que el gráfico dibuje dos líneas, que la selección sobreviva al
reload, que el POST del chat pase el CSRF **desde un navegador de verdad**, que el agente sin
configurar lo diga en vez de inventar, y que a 360 px no haya overflow horizontal. Además escribe
capturas en `/tmp/ui-shots/` para revisar el resultado a ojo.

Esa última parte es la que faltaba: sin navegador, "responsive" y "se ve bien" eran afirmaciones sin
evidencia. Corriendo Playwright aparecieron dos defectos reales que ninguna otra suite podía ver ---los
decimales de las cards los formateaba AntD con punto en una UI en español, y los ticks del eje X se
pisaban a 360 px--- más un locator mío que era un falso positivo.

Eval set del agente (9 casos, bonus):

```bash
docker compose run --rm -e RUN_MIGRATIONS=0 -v "$PWD/backend:/app" backend python eval/score.py
docker compose run --rm -e RUN_MIGRATIONS=0 -e LLM_API_KEY=... -v "$PWD/backend:/app" backend python eval/score.py --live
```

Sin `--live` valida el eval set contra la base: si un caso "grounded" no tiene filas detrás, el eval
set miente y el score no significaría nada.

`--live` espera `--delay` segundos entre casos (15 por defecto) a propósito: el free tier de
Gemini aguanta **2 a 4 pedidos por minuto**, y un `429` no es una falla del agente. Sin
espaciado, los nueve casos vuelven `llm_error (RateLimitError)` y el score da cero por un
motivo que no tiene nada que ver con lo que se quiere medir. Con clave paga o con Groq el
límite desaparece. Puntúa tres cosas por caso: veredicto (fundamentar /
abstenerse / pedir aclaración), tool usada, y —en agregados— que un número de la respuesta coincida
con el que tiene la base dentro de tolerancia. Ese último es el único que una respuesta bien escrita
no puede satisfacer por casualidad.

---

## Variables de entorno

Ver `.env.example` para el catálogo completo con comentarios. Las que importan:

> `docker compose` lee `.env`, no `.env.example`, así que la copia es manual: `cp .env.example .env`. El
> template no lleva valores reales — la API key del LLM va vacía y se completa en tu copia local.
> El clima no necesita key: Open-Meteo es gratuito y sin credenciales.

| Variable | Default | Para qué |
| --- | --- | --- |
| `OPEN_METEO_BASE_URL` | `https://api.open-meteo.com/v1/forecast` | Endpoint del proveedor de clima (sin key) |
| `OPEN_METEO_TIMEOUT_SECONDS` | 5 | Timeout de cada request al proveedor |
| `LLM_MODEL` | `groq/openai/gpt-oss-20b` | Proveedor del agente, sin tocar código |
| `LLM_API_KEY` | vacío | Credencial del LLM, sólo backend |
| `WEATHER_FETCH_INTERVAL_SECONDS` | 30 | TTL de cache = dedupe = intervalo de beat (la ventana única) |
| `WEATHER_ERROR_CACHE_TTL_SECONDS` | 15 | Cuánto se evita reintentar un proveedor caído |
| `WEATHER_TRACKED_CITY_WINDOW_MINUTES` | 10 | Cuánto sigue "observada" una ciudad |
| `WEATHER_SERIES_HOURS` | 24 | Ventana de los gráficos |
| `LLM_MAX_TOOL_ITERATIONS` | 4 | Tope de rondas de tools |
| `FRONTEND_PORT` | 8080 | Puerto del host para la UI |

### Cómo obtener la key del LLM

| Key | Dónde | Ojo con esto |
| --- | --- | --- |
| `LLM_API_KEY` | https://aistudio.google.com/apikey | desde el **28/05/2026** las keys nuevas de AI Studio son auth keys con formato **`AQ.Ab…`** (53 caracteres), no `AIza…`; la lista las muestra **enmascaradas**, hay que abrir el detalle y usar "Copy key" |

No se versiona: `.env` está en `.gitignore` desde el primer commit, así que la
key no entra al repositorio en el flujo normal de trabajo.

---

## Limitaciones (y qué haría distinto)

- **La API key del LLM es del evaluador.** Open-Meteo no necesita key: el clima en vivo funciona
  siempre; si el proveedor se cae, la app entra en modo degradado y está dicho, visible en la UI,
  no escondido.
- **Un grupo de WebSocket para todos.** Con cientos de clientes mirando ciudades disjuntas, el paso
  siguiente es `weather.{city}`. A esta escala sería sobre-ingeniería.
- **Sin autenticación**, tal como pide el enunciado. En producción: auth por token, rate limiting por
  IP en `/api/chat/messages/` (hoy no hay), y `SECURE_*` activados por entorno.
- **Sin particionado de `WeatherData`.** Con retención de un año y una ciudad cada 30s son ~1M filas
  por ciudad; ahí tocaría partición por rango de fecha y una política de retención. Hoy el índice
  compuesto alcanza.
- **El chat no hace streaming** (era opcional). El run entero tarda un turno de modelo.
- **No hay Celery para el agente.** El chat es sincrónico por diseño: la respuesta necesita el
  resultado de las tools, y un job asincrónico sólo agrega una máquina de estados sin mejorar la UX
  mientras no haya streaming.
- **El seed es sintético.** Un entorno real arrancaría con la tabla vacía y un primer fetch.
- **Los tests del frontend no verifican layout.** Corren en Node con `react-dom/server`: prueban copy,
  marcado y lógica pura, no el breakpoint de 360 px ni el autoscroll. Esa mitad se valida abriendo la
  aplicación.

---

## Tiempo real invertido

Cuatro sesiones, con el repositorio como fuente (no con memoria del autor). La *ventana* es el intervalo
entre el primer y el último commit del día: actividad registrada, no horas de trabajo.

| Fecha | Ventana | Commits | Qué pasó |
| --- | --- | --- | --- |
| 25/11 | 08:50 → 19:00 | 24 | construcción completa: backend, agente y tools, frontend, tests, documentación |
| 26/11 | 15:44 → 16:54 | 5 | arranque del stack, diagnóstico del 502 y fix del upstream en nginx, índice funcional para el filtro por ciudad, verificación ejecutable del proxy y e2e de punta a punta |
| 27/11 | 09:01 | 1 | el script de verificación se caía por una variable no ligada |
| 28/11 | 16:27 → 16:29 | 4 | dos defectos encontrados midiendo contra el stack vivo: el WebSocket que moría cada ~25 s con `1011` y el dedupe que escribía una fila por tick; más el rename del template |

```bash
# la numeración por día, tal como la reporta el repo
git log --format='%ad' --date=format:'%Y-%m-%d' | sort | uniq -c
```

Distribución aproximada del esfuerzo de la primera sesión: arquitectura y decisiones ~15%, backend
(servicio, cache, API, WS, beat) ~35%, agente y tools ~20%, frontend ~20%, tests y documentación ~10%.

> Ninguna de las tres sesiones posteriores agregó alcance: el dashboard devolvía `502` porque nginx
> cacheaba la IP vieja del backend, faltaba un índice para el filtro `iexact`, un script de verificación
> se caía por una variable no ligada, el WebSocket moría cada ~25 s y el dedupe inflaba la tabla. Es
> corrección y operación real sobre lo entregado, en commits de unidad separados.

---

## Estructura

```
backend/
  config/            settings, ASGI, Celery, manejo de errores
  weather/           dominio climático
    services/        open_meteo (cliente), snapshots (orquestación), realtime (fan-out)
    queries.py       agregación y downsampling en SQL
    validation.py    reglas compartidas por endpoints y tools
    tests, urls, views, serializers, consumers, tasks
  assistant/         agente, tools tipadas, modelos de chat
  eval/              eval set + script de score
  tests/             suite de API, snapshots, tools y WebSocket
frontend/
  .npmrc             política de instalación (cuarentena, frozen lockfile, sin scripts libres)
  pnpm-workspace.yaml excepciones explícitas: allowBuilds { esbuild }
  src/lib/api.ts     cliente HTTP único (misma origen, errores normalizados, CSRF)
  src/components/    dashboard, tabla, gráficos, chat
  nginx.conf         proxy /api y /ws, headers de seguridad
odd/tasks/           documento de especificación y trazabilidad del trabajo
```
