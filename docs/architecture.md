# Diagrama de arquitectura

Complemento visual del README. Los diagramas son Mermaid: se renderizan en GitHub sin plugins.

## Componentes

```mermaid
flowchart TB
    subgraph cliente["Navegador"]
        UI["React 18 + Vite<br/>AntD 5 · Recharts · TanStack Query"]
    end

    subgraph edge["nginx (contenedor frontend)"]
        NGX["build estático<br/>proxy /api · /ws"]
    end

    subgraph backend["backend (Daphne, ASGI)"]
        API["DRF APIViews<br/>validación → servicios"]
        SVC["weather/services/snapshots.py<br/>resolución cache → API → DB"]
        QRY["weather/queries.py<br/>agregación y downsampling en SQL"]
        WSC["Channels consumer<br/>group weather"]
        AGT["assistant/agent.py<br/>loop LiteLLM + tools"]
    end

    subgraph tasks["Celery"]
        BEAT["beat cada 30s"]
        WRK["worker"]
    end

    subgraph datos["Persistencia"]
        R0[("Redis db0<br/>cache · sesiones · rate limit")]
        R1[("Redis db1<br/>channel layer")]
        R2[("Redis db2<br/>broker")]
        PG[("PostgreSQL<br/>histórico · chat · runs")]
    end

    OM["Open-Meteo API<br/>(sin API key)"]
    LLM["Proveedor LLM<br/>(vía LiteLLM)"]

    UI -->|HTTP| NGX
    UI -->|WebSocket| NGX
    NGX --> API
    NGX --> WSC
    API --> SVC
    API --> QRY
    API --> AGT
    SVC --> R0
    SVC --> PG
    SVC -->|fallback| OM
    SVC -->|broadcast| R1
    WSC --> R1
    R1 --> WSC
    AGT --> LLM
    AGT --> PG
    BEAT --> R2
    R2 --> WRK
    WRK --> SVC
    QRY --> PG
```

## Lectura del dashboard (una sola llamada)

```mermaid
sequenceDiagram
    participant B as Navegador
    participant N as nginx
    participant D as Django (DRF)
    participant S as snapshots.py
    participant C as Redis (cache)
    participant P as PostgreSQL
    participant W as Open-Meteo

    B->>N: GET /api/dashboard-data/?cities=Madrid,Lima
    N->>D: proxy (misma origen)
    D->>P: marca TrackedCity (habilita el realtime)
    loop por ciudad
        D->>S: get_snapshot(city)
        S->>C: get snapshot:{city}
        alt cache hit (< 30s)
            C-->>S: payload
            S-->>D: source="cache"
        else sin cache
            S->>P: última fila de la ciudad
            alt fila dentro de la ventana
                P-->>S: fila reciente
                S-->>D: source="cache"
            else fila vieja o inexistente
                S->>W: GET /v1/forecast?current=...&wind_speed_unit=ms
                alt API ok
                    W-->>S: observación
                    S->>P: insert (dedupe por ventana + advisory lock)
                    S->>C: set snapshot (TTL = frescura restante)
                    S-->>D: source="live"
                else API caída
                    S->>C: set error:{city} (15s)
                    S->>P: última fila conocida
                    S-->>D: source="db_fallback" + age_seconds
                end
            end
        end
    end
    D->>P: serie downsampleada en SQL (bucket = ventana/180) + agregados
    D->>C: forecast:{city} cacheado y, si hay <2 obs o huecos >90m,<br/>horas recientes de Open-Meteo (Redis-only, `estimated`)
    D-->>N: {cities (+forecast), series (+estimated), stats, degraded}
    N-->>B: JSON
```

## Refresco periódico y push por WebSocket

```mermaid
sequenceDiagram
    participant Beat as Celery beat
    participant Q as Redis (broker)
    participant Wk as Celery worker
    participant S as snapshots.py
    participant P as PostgreSQL
    participant CH as Redis (channel layer)
    participant WS as Consumer
    participant B as Navegador

    Note over B,WS: el navegador ya está suscripto a /ws/weather/
    loop cada 30s
        Beat->>Q: weather.refresh_tracked_cities
        Q->>Wk: tarea (expira a los 60s si llega tarde)
        Wk->>P: ciudades con last_requested_at en los últimos 10 min
        loop por ciudad observada
            Wk->>S: refresh_city(city)
            alt proveedor ok
                S->>P: insert si pasó la ventana
                S->>CH: group_send weather.update (después del commit)
                CH->>WS: evento
                WS->>B: {event: "weather.update", payload}
                B->>B: setQueryData → cards y gráfico se actualizan
            else proveedor caído
                S->>S: cache negativo (15s sin reintentar)
            end
        end
    end
```

## Turno del agente (Parte B)

```mermaid
sequenceDiagram
    participant B as Navegador
    participant D as Django (CSRF + Sesión + Throttle)
    participant A as agent.py (Guardrails)
    participant L as LiteLLM
    participant T as tools.py
    participant P as PostgreSQL / Open-Meteo

    B->>D: POST /api/chat/messages/stream/ {content}
    D->>P: valida session_key y guarda Message(user)
    D->>A: iter_agent_steps(conversation)
    alt prefiltro bloquea injection o código
        A-->>D: SCOPE_REFUSAL_MESSAGE (0 tokens LLM)
    else pasa prefiltro
        Note over A: envuelve input en <consulta_usuario>
        loop hasta LLM_MAX_TOOL_ITERATIONS (4)
            A->>L: completion(messages, tools)
            alt el modelo pide una tool
                L-->>A: tool_calls
                loop por tool call
                    A-->>D: SSE event: status (tool)
                    A->>T: execute_tool(name, args)
                    T->>T: valida args (Pydantic, extra=forbid)
                    T->>P: consulta ORM/Postgres o Open-Meteo en vivo
                    P-->>T: filas / agregado / pronóstico
                    T-->>A: ToolResult + filtros + row_count
                end
                opt todas las tools devolvieron 0 filas
                    A->>A: siguiente turno SIN tools + abstención
                end
            else texto final
                L-->>A: JSON {"in_scope", "answer"}
            end
        end
        A->>A: _extract_structured_answer + _guard_output
    end
    D->>P: Message(assistant) + AgentRun + ToolCall[]
    D-->>B: SSE event: delta (fragmentos validados)
    D-->>B: SSE event: done {conversation, messages, run}
```
