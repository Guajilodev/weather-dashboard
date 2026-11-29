# Weather Dashboard + Agente — Prueba Técnica Advanced Developer 1

Dashboard full stack que compara el clima de dos ciudades con cache Redis, persistencia Postgres,
WebSocket en tiempo real (Celery beat), export CSV, y un agente con tools tipadas vía LiteLLM.
Alcance: Parte A completa + Parte B (bonus). Ejecutable con un solo `docker compose up`.

## Specs

**S1 — Funcionalidad obligatoria del dashboard (Parte A).**
"La aplicación debe permitir: Seleccionar dos ciudades / Consultar y almacenar datos climáticos /
Visualizar información en un dashboard / Comparar datos en gráficos / Actualizar datos en tiempo real /
Exportar datos a CSV"

**S2 — Stack y modelo requeridos.**
"Tecnologías requeridas: Django, Django REST Framework, PostgreSQL, Redis (cache obligatorio), WebSockets
(Django Channels). Celery opcional y valorado. Modelo principal WeatherData: id, city, temperature, humidity,
wind_speed, timestamp."

**S3 — API REST mínima.**
"API REST mínima: GET /weather/ (paginado), GET /weather?city=..., endpoint optimizado /dashboard-data/,
endpoint de exportación CSV." y "Paginación backend consumida correctamente por el frontend."

**S4 — Integración externa, cache y resiliencia.**
"Integración con API externa (OpenWeather u otra); manejar errores y caídas." / "Persistencia del histórico
y consultas eficientes." / "Cache Redis de datos recientes por ciudad con TTL documentado." /
"Resiliencia: fallback a datos en DB si falla la API externa; logs claros."

**S5 — Tiempo real.**
"Tiempo real: emitir eventos al insertar datos; canal WebSocket para el frontend."

**S6 — Seguridad sin autenticación.**
"Seguridad sin autenticación: validación de inputs; prevención básica de SQL injection, XSS y CSRF si aplica."

**S7 — Frontend.**
"Dashboard: comparación de dos ciudades; cards con temperatura, humedad y viento." / "Tabla de WeatherData
con paginación backend+frontend y filtro por ciudad." / "Gráficos de series de tiempo y comparación entre
ciudades." / "Conexión WebSocket y actualización automática de la UI." / "Exportación CSV." /
"Loading states, manejo de errores y diseño responsive."

**S8 — Infraestructura.**
"Docker + docker-compose con servicios: backend, frontend, Redis, PostgreSQL. Todo se debe levantar
localmente con un solo docker compose up."

**S9 — Tools tipadas del agente.**
"consulta_clima: filtrar por ciudad y/o rango de fechas; devolver filas o agregados desde la DB (nunca
inventar)." / "calcular_estadistica: promedio/mín/máx de temperatura (u otra métrica) sobre un subconjunto;
aritmética en backend, no en el LLM." / "Sin SQL arbitrario, sin shell, sin URLs libres. Args validados."
Nombres canónicos de las tools: `consultar_clima`, `calcular_estadistica`.

**S10 — Comportamiento del agente.**
"Elegir tools y devolver evidencia (ciudad, filtros, IDs o conteos usados)." / "Abstenerse si no hay datos
o falta un parámetro; pedir aclaración en vez de inventar." / "Manejar error de tool o de LLM de forma
visible y segura (sin filtrar secrets)." / "Credenciales del LLM solo en backend; .env.example sin valores
reales."

**S11 — LiteLLM obligatorio.**
"La integración debe hacerse con LiteLLM (SDK o proxy) para que el modelo/proveedor se pueda cambiar solo
por configuración (p. ej. variable LLM_MODEL en .env), sin vendor lock-in ni cambios de código. Documenta
el modelo usado y cómo cambiarlo."

**S12 — Persistencia del chat.**
"Conversaciones/mensajes y, de ser posible, un registro breve de runs o tool calls (nombre, args, salida
saneada). El historial debe sobrevivir al recargar."

**S13 — Frontend del chat.**
"Input + historial; indicador de estado del run; vista breve de qué tools se llamaron (sin secrets).
Streaming no obligatorio."

**S14 — Entregables.**
"Repositorio público en GitHub: código, docker-compose, seed o migraciones, .env.example, README." /
"Aplicación ejecutable localmente con docker compose up (Parte A, y el chat si hiciste la Parte B)." /
"README con: arquitectura, decisiones y trade-offs, cómo levantar, variables, diseño del agente/tools,
limitaciones, tiempo real invertido." / "Video (máx. 10 a 15 min, enlace en Google Drive u otro)
explicando el flujo de desarrollo (código), la UI del aplicativo y, si hiciste la Parte B, el chat con el
agente (qué tools usa y un caso sin datos). Sin mostrar secrets."

**S15 — Bonus comprometidos (del listado opcional).**
"Celery para jobs de refresco de clima." / "Reconexión WebSocket robusta." / "Eval set pequeño del agente
(5 a 10 preguntas con respuesta esperada) y script de score." / "Tests de API/tools críticos." /
"Diagrama de arquitectura." No se comprometen: streaming, deploy público con URL.

**S16 — Decisiones del usuario (fuera del enunciado, tomadas en esta sesión).**
"Celery beat + TrackedCity (real)" para el tiempo real; "Gemini free" como proveedor LLM de la Parte B
(`LLM_MODEL=gemini/gemini-2.0-flash`); "README en español, código en inglés".

## Tasks

| ID | Spec | Descripción | Ruta | Commit |
| --- | --- | --- | --- | --- |
| T1 | S8, S14 | Esqueleto Docker: compose (postgres, redis, backend, frontend, worker, beat), Dockerfiles multi-stage, nginx con proxy, plantilla de entorno, .gitignore | inline | 94ae5c7 |
| T2 | S2 | Proyecto Django + settings por entorno + modelo WeatherData + índice (city, -timestamp) + migración | inline | 94ae5c7 |
| T3 | S3, S4 | Servicio de clima: cliente OpenWeather, ventana de dedupe, cache Redis de 2 capas + cache negativo, fallback a DB, modo degradado | inline | 69b1838 |
| T4 | S3, S6 | API REST: /weather/ paginado con filtro, /weather/export/ CSV streaming, /dashboard-data/, /cities/, /health/deps/, validación de inputs | inline | 69b1838 |
| T5 | S5, S6 | Channels: ASGI/Daphne, consumer con AllowedHostsOriginValidator, grupo weather, broadcast al insertar | inline | 69b1838 |
| T6 | S5, S15 | Celery: worker + beat, modelo TrackedCity, tarea de refresco cada 30s de ciudades observadas | inline | 69b1838 |
| T7 | S7 | Frontend base: Vite + AntD + TanStack Query, layout responsive, selectores de dos ciudades, cards comparativas | worker | 7a80278 |
| T8 | S7, S3 | Frontend tabla: AntD Table con paginación server-side, filtro por ciudad, export CSV | worker | 7a80278 |
| T9 | S7, S5 | Frontend gráficos + WebSocket con reconexión + badges de modo degradado | worker | 7a80278 |
| T10 | S9, S10, S11, S12 | Agente backend: modelos Conversation/Message/AgentRun/ToolCall, tools tipadas, loop LiteLLM acotado, abstención forzada, endpoint de chat | inline+worker | 75366fc, 10e364f |
| T11 | S13, S12 | Frontend chat: historial, input, estado del run, panel de tool calls, persistencia al recargar | worker | 3e57e09 |
| T1b | S8 | Migración del frontend de npm a pnpm con política de cadena de suministro | inline | 1be2f21 |
| T12 | S15 | Tests de API y tools, eval set (5-10 preguntas) + script de score, seed de datos | inline | dbd1993, 1cca3af |
| T13 | S14 | README completo + diagrama de arquitectura + tiempo invertido | inline | b5b96df |

## Log

**L1** — "lee el documento pdf que hay en el directorio"

**L2** — "de plano, olvidate de los 5 dias, esto lo sacamos hoy porque pa eso hay tokens, primero ataquemos
arquitectura que es lo mas importante al final del dia"

**L3** — Decisiones de arquitectura acordadas: (a) tiempo real con Celery beat + modelo `TrackedCity`
—el dashboard marca las ciudades que el usuario mira, beat refresca cada 30s las vistas en los últimos
10 min y el WebSocket empuja datos no solicitados; (b) Parte B con Gemini free vía `LLM_MODEL`;
(c) README en español, código/commits/UI técnica en inglés.

**L4** — D2 política de escritura: máximo una fila por ciudad por ventana de 30s; `WEATHER_FETCH_INTERVAL_SECONDS`
es la única constante que fija TTL de cache, ventana de dedupe e intervalo de beat.

**L5** — D3: Redis con bases separadas (db0 cache, db1 channel layer, db2 broker Celery) para evitar colisión
entre `KEYS`/prefijos de cache y el channel layer de Channels.

**L6** — D5: misma origen vía nginx (`/api/` y `/ws/` proxeados) ⇒ sin CORS, sin `django-cors-headers`,
sin `VITE_API_URL`; CSRF real por cookie + `X-CSRFToken`.

**L7** — D6: toda respuesta lleva `source` ∈ `live|db_fallback|stale_db` para demostrar el fallback en la UI.

**L8** — El harness de esta sesión bloquea escribir rutas `.env*`. La plantilla se entrega como
`env.example` (sin punto) y el README indica `cp env.example .env`. Sin archivo `.env` el stack igual
levanta porque el compose interpola `${VAR:-default}` con valores funcionales.

**L9** — Los servicios `db` y `redis` no publican puertos al host: publicarlos choca con instancias locales
(6379 ya estaba ocupado en la máquina de desarrollo) y rompe el criterio de "un solo `docker compose up`".
Se inspeccionan con `docker compose exec`.

**L10** — `seed_weather` genera histórico **sintético** determinista (24h cada 5min por ciudad) para que el
dashboard sea demostrable sin API key. Es idempotente (no hace nada si hay filas) y se ejecuta en el primer
boot con `RUN_SEED=1`. El README lo declara explícitamente como dato no medido.

**L11** — Tamaño de las unidades: T1+T2 = 2274 líneas autoradas; T3-T6 = 642. Ambas por encima del objetivo
de ~400 líneas porque son slices de andamiaje (compose, Dockerfiles, migración inicial) donde partir más
produce commits no verificables por separado. Registrado acá como evidencia.

**L12** — Bug encontrado por verificación en runtime y corregido: `CELERY_BEAT_SCHEDULE` usaba
`weather.tasks.refresh_tracked_cities` mientras el `@shared_task` se registra como
`weather.refresh_tracked_cities`; el worker fallaba con `KeyError` en cada tick.

**L13** — Bug encontrado por verificación y corregido: nginx pasaba `Host $host`, sin puerto, así que DRF
generaba links de paginación a `http://localhost/...` cuando el navegador está en `:8080`. Se cambió a
`$http_host`.

**L14** — `/api/dashboard-data/` incluye `provider_configured` para que la UI distinga "nadie configuró una
API key" de "el proveedor está caído": ambos casos dan `source=db_fallback` pero significan cosas distintas.

**L15** — Migración del frontend de npm a pnpm (pedido del usuario, no del enunciado): hoisting
aislado, lifecycle scripts bloqueados por defecto con `allowBuilds` explícito sólo para `esbuild`,
ventana de cuarentena de 24h (`minimum-release-age`) y `frozen-lockfile`. Detalle que costó: **pnpm 11
renombró la clave de aprobación** de `onlyBuiltDependencies` (10.x) a `allowBuilds`; con la vieja, pnpm
la ignora en silencio. Además Corepack en Docker necesita `COREPACK_ENABLE_DOWNLOAD_PROMPT=0` porque no
hay TTY.

**L16** — Bug de seguridad encontrado **por verificación en runtime, no por revisión de código**: un
`POST /api/chat/messages/` sin token CSRF respondía **201**. Causa estructural: `APIView.as_view()`
envuelve toda vista con `csrf_exempt` y DRF sólo aplica CSRF vía `SessionAuthentication`; sin
autenticación, `CsrfViewMiddleware` nunca corría sobre la API. Corregido con `CsrfProtectedAPIView`
(`config/api.py`) + `CSRF_FAILURE_VIEW` para que el 403 mantenga el envelope JSON. Los tests usan
`Client(enforce_csrf_checks=True)` porque el cliente de test de Django **no** valida CSRF por defecto:
así es como una protección ausente sobrevive a una suite en verde.

**L17** — Defecto de orquestación: el primer despacho del worker de backend se bloqueó porque el harness
inyectó rutas de skill inexistentes (`~/.claude/skills/gentle-ai-coding`, `gentle-review`). Se
re-despachó con un waiver explícito (`skill_resolution: none`) sin cambiar el alcance del trabajo.

**L18** — Deviaciones aceptadas del worker de la API de chat: `POST /messages/` devuelve el objeto
conversación completo (superset útil para el sidebar), la derivación de título aplica también a
conversaciones vacías creadas explícitamente, `conversation_id` inexistente responde 404, y
`GET /conversations/` no está paginado pero conserva la clave `results` de DRF. Las cuatro son
razonables y quedan como contrato.

**L19** — El bundle del frontend salía como un único chunk de 1.6 MB. Se separó antd (~1.1 MB) y
recharts (432 kB) de los 66 kB propios. Se probó un split por ruta de paquete y produjo
`Circular chunk: antd -> vendor -> antd`, así que se usa la agrupación explícita. El límite de tamaño
de chunk se sube a 1200 kB **con comentario**: el peso de Ant Design es un trade-off declarado, no algo
que la config esconde.

**L20** — Pendiente y declarado como tal: (a) la actualización en vivo del dashboard no está
**observada visualmente** — sin `OPENWEATHER_API_KEY` no se insertan filas nuevas; sí está probado el
broadcast desde el contenedor vivo y el push en un test con `WebsocketCommunicator` sobre el ASGI real;
(b) el eval set del agente corrió en dry-run, no `--live`, por falta de key.

**L21** — El worker del chat escaló una decisión que era técnica, no del humano: `api.ts` exponía sólo
`get`/`post`, así que `DELETE /api/chat/conversations/<id>/` era inalcanzable desde la UI. Resuelto con
`api.del` como wrapper sobre el `request()` privado —hereda token CSRF, credenciales y el mapeo de
envelope a `ApiError`— en vez de un `fetch` directo en el hook, que habría duplicado esas reglas y roto
la invariante de un solo camino de error.

**L22** — 43 assertions que el worker había escrito en `/tmp` se promovieron a `frontend/tests/` con
vitest (dev-only, sin excepciones de política en `.npmrc`): 63 tests. Además `tsconfig.json` ahora
incluye `tests` y `vitest.config.ts`; antes las suites se transpilaban pero **no se chequeaban**, así
que un prop mal escrito fallaba en runtime en vez de en `tsc`.

**L23** — Verificación de arranque limpio (`docker compose down -v` + `up --build`), que es el criterio
de Docker: migraciones aplicadas desde cero (`assistant.0001_initial`, `weather.0001_initial`), seed de
1728 filas en 6 ciudades, 4 healthchecks en verde, los 6 endpoints en 200, los 4 assets del build en
200, CSV en `text/csv`, handshake WebSocket en `101`, y el beat emitiendo tick con el worker
ejecutándolo (`refresh tick done cities=2 created=0 skipped=0 failed=2` — los dos fallos son el
proveedor sin key, que es el estado esperado).

**L24** — Revisión nativa (RDD `on`): el assess del rango completo dio `reviewDue: true` por riesgo alto
(13.586 líneas, 111 archivos), y el único `reason` que eleva el tier es `backend/entrypoint.sh`
(modo ejecutable + proceso shell). Se intentó revisar y **el proveedor no lo admite**:

| Candidato | Resultado |
| --- | --- |
| `master..HEAD` (14 commits, 13.586 líneas) | `lens_context_budget_exceeded` |
| slice de infraestructura `94ae5c7` (5.635 líneas, con el lockfile commiteado) | `lens_context_budget_exceeded`, incluso con 1 lente |
| slice del pipeline de clima `69b1838` (649 líneas) | `medium`, `reviewDue: false` |
| slice de API de chat + CSRF `10e364f` (799 líneas) | `medium`, `reviewDue: false` |

En todos los casos `mutation_performed: none`: no se creó authority, así que no hay lease que
abandonar ni nada que reparar. La conclusión honesta es que **la revisión nativa no es ejecutable sobre
este entregable**: el único slice que la ruta marca como debido es el de infraestructura, y ese
candidato incluye un lockfile de 5.341 líneas que por sí solo excede el presupuesto. La rama queda en
commits de unidad de trabajo, así que un revisor puede pedir la revisión de un slice acotado cuando
exista uno por debajo del presupuesto.

**L25** — Las premisas de `L20` quedaron viejas y nadie las revalidó. Con `OPENWEATHER_API_KEY`
configurada (`provider_configured: true`, `source: "live"`, `created=2` por tick), los dos pendientes
deliberados dejan de estar bloqueados; medirlos destapó dos defectos reales:

| Medición | Antes | Después |
| --- | --- | --- |
| `Timeout reading from redis` en el backend | 1008 líneas / 60 min (~24 por minuto) | 0 en 3 minutos |
| Vida de un WebSocket contra `:8080` | cerrado con `1011` a los ~25 s | sigue abierto a los 70 s |
| Filas por instante observado (Bogotá, 90 min) | 50 filas / 5 instantes | 1 fila / 1 instante |
| `refresh tick done` | `created=2` en cada tick | `created=0 skipped=2` |

1. **WebSocket (defecto, arreglado).** `channels_redis` espera mensajes con `bzpopmin(timeout=5)` y
   `redis-py 8.2.0` trae `socket_timeout` por defecto de exactamente 5 s (`DEFAULT_SOCKET_TIMEOUT`).
   Los dos plazos empatan, el read pierde la carrera y levanta `redis.exceptions.TimeoutError`, que la
   capa no atrapa: daphne cierra el socket con `1011` y el feed en vivo queda degradado a polling REST
   sin avisar a nadie. Aislado con un `bzpopmin` sobre un cliente pelado: `t=1..4` devuelven `None`,
   `t=5` levanta. Arreglo: `socket_timeout: 30` explícito en `CHANNEL_LAYERS`, con test de invariante
   en `test_websocket.py` para que el default del cliente no vuelva a empatar.

2. **Dedupe (defecto, arreglado).** `persist_observation` comparaba la *edad de la observación* contra
   `WEATHER_FETCH_INTERVAL_SECONDS`. OpenWeather republica el mismo instante durante minutos, así que
   cualquier observación con más de 30 s de antigüedad nunca entraba en la ventana y se insertaba otra
   vez en cada tick. Arreglo: identidad primero (misma ciudad + mismo timestamp = misma observación) y
   la ventana queda como guarda secundaria. Tests: la observación vieja no se duplica, y una observación
   distinta sigue insertándose.

3. **Eval set (medido, sin arreglar).** `python eval/score.py --live` → **4/9 (44 %)**. Los fallos son
   mayormente del fixture, no del agente: los casos piden ventanas de 24 h/48 h para ciudades que el
   pipeline no refresca (Madrid y Lima tienen datos de hace dos días, 0 muestras en la ventana), y
   `max-wind-bogota` espera el máximo de las últimas 48 h (3.09) mientras el agente responde el máximo
   histórico (5.95), que es lo que la pregunta dice literalmente. Necesita decisión de producto:
   ventanas más anchas, o refrescar también las ciudades que usa el eval.

4. **Pendiente que necesita autorización explícita:** la tabla quedó con **3357 filas / 1844
   observaciones distintas = 1513 filas duplicadas (45 %)** escritas antes del arreglo. No se borró
   nada; limpiar datos almacenados es destructivo y requiere pedido explícito.

**L26** — El revisor humano toma el mando del criterio a partir de acá. Su directiva, textual:

> ok, hasta aqui todas las deciciones fueron tomadas sin que yo te guiara. Para efectos de mostrar que
> se programar a partir de este momento, registraremos los cambios que voy a ir detectando despues.
> Principal defecto en back, exceso de comentarios, en front es horrible el frontend y no he revisado
> del todo el readme

Los hallazgos quedan en `odd/revision-humana.md`: H1 exceso de comentarios en el backend, H2 el frontend,
H3 el README sin terminar de revisar. Ese archivo es del revisor: se completa con su texto, no con
inferencias del agente, y ningún hallazgo se trabaja sin que él lo indique. Nota de contexto: el exceso de
comentarios es el mismo eje que marcaron las lentes R2 de la revisión nativa (comentarios que narran el
incidente en vez de la invariante), así que hay dos lecturas independientes coincidiendo.
