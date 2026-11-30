# Floating Chat & City Map UI Upgrade
Branch: `feat/floating-chat-city-map` | Delivery: `ask-on-risk` | Forecast: ~750 authored lines
Runners: `pnpm --dir frontend test`, `pnpm --dir frontend run build`, `docker compose exec backend pytest`, `pnpm --dir frontend test:e2e`

## Specs

- **S1 — City Coordinates in Backend API**: Persist optional `latitude` and `longitude` from OpenWeather `coord` onto `TrackedCity` (nullable fields, additive migration) with fallback coordinates for default seeded cities (`Buenos Aires`, `Madrid`, `Ciudad de México`, `Bogotá`, `Santiago`, `Lima`). Expose optional `coordinates: { lat, lon } | null` per city in `GET /api/dashboard-data/` and `coordinates` map in `GET /api/cities/` without breaking existing contracts. Keep backend Python edits free of docstrings and narrative comments.
- **S2 — Interactive City Map (Leaflet + OpenStreetMap)**: Render a real map using `leaflet` + OpenStreetMap tiles (soft desaturated CSS filter, zero API key required; switched from CARTO after visual check showed CARTO now renders API-key watermarks) showing the selected cities with temperature pill markers, connecting line, Haversine distance badge, and interactive click modes (`Consultar IA`, `Elegir 1`, `Elegir 2`). Fit bounds automatically to active cities, isolate Leaflet z-index from sticky header/floating chat, and degrade gracefully if coordinates are missing.
- **S3 — Non-blocking Floating AI Chat**: Replace the bottom-stacked `<ChatPanel />` in `App.tsx` with a bottom-right floating launcher button (`Agente IA` + `⌘K` / `Ctrl+K`) and a non-blocking floating chat window (no modal backdrop/overlay so the user can keep interacting with the map, selectors, cards, and charts while chatting). Include compact/expanded toggle, minimize without losing conversation state, and pass `selected_cities` + browser `timezone` to `POST /api/chat/messages/`.
- **S4 — Existing Ant Design UI Integration & Contextual Triggers**: Keep and upgrade the existing Ant Design UI (`App.tsx`, `CityCards`, `SeriesChart`, `WeatherTable`, `styles.css`) into a cleaner Bento-like grid pairing the map and city cards, adding contextual `"Preguntar al agente"` triggers on city cards, chart, and map pins that open the floating chat with the prompt ready. Update Vitest and Playwright E2E tests accordingly while preserving WCAG header contrast, comma decimals, URL persistence, CSV export, and WebSocket live updates.

## Tasks

- [x] **T1** (`S1`, route: inline, risk: item 1 — additive nullable Django migration, commit: `fcbd260`): Persist OpenWeather `coord` on `TrackedCity`, add seeded-city fallback coordinates, expose `coordinates` in `/api/dashboard-data/` and `/api/cities/`, and add pytest coverage (89/89 green).
- [x] **T2** (`S2`, route: inline, risk: item 5 — new frontend dependency `leaflet` + `@types/leaflet`, commit: `d14684c`): Install Leaflet, add pure geo helper + Vitest tests (67/67 green + `tsc --noEmit` green), implement `CityMap.tsx` with CARTO tiles, markers, distance arc, and click modes.
- [x] **T3** (`S3`, `S4`, route: inline, risk: item 3 — changes chat layout & E2E interaction flow, commit: `06c7cf1`): Pass `selected_cities`/`timezone` in `useChat`, build `FloatingChat.tsx` wrapping `ChatPanel.tsx`, upgrade `App.tsx`/`CityCards.tsx`/`SeriesChart.tsx`/`CityMap.tsx` (switched tiles to OSM with soft CSS filter after visual check caught CARTO API key watermark)/`styles.css`, and update Vitest (69/69 green) + Playwright E2E (`chat.spec.ts` + `layout.spec.ts`: 22/22 green across Firefox & Chromium).
- [x] **T4** (`S1`–`S4`, route: delegated verifier for high-risk items 1 & 5): Independent read-only verifier (`a1fbf1c0-fe6e-461f-857c-a9c0e33f542c`) passed S1/S2/S3 and caught 1 S4 mobile expanded-chat CSS specificity bug + 1 S2 tooltip escaping hardening note; both fixed and re-verified with Vitest (69/69), `tsc --noEmit && vite build`, and Playwright mobile expanded check (2/2 Firefox + Chromium).

## Log

- **L1 (2026-11-29)**:
  - User: `"dame ideas para una ui de clima que ademas tiene un agente de chat d eia"`
  - User: `"Pero antes de tocar codigo quiero ver ejemplos"`
  - User: `"Mejora, hay forma de poner un mapa para ver las ciudades seleccionadas?"`
  - User: `"Pero a ver, porque vas a dibujar el mapa? no hay un servicio que ya lo tenga?"`
  - User: `"El chat puede ser un boton flotante y que sea una ventana flotante no que bloquee"`
  - User: `"Ok ahora esto lo puedes implementar usando ya la ui existente?"`
- **L2 (2026-11-29)**: Explored codebase via read-only explorer (`d14b8a03-ce27-493c-98a9-cd6f3c3ae442`). Verified `frontend/nginx.conf` has no CSP blocking external tiles, `POST /api/chat/messages/` already accepts `selected_cities` and `timezone`, and `TrackedCity`/`Observation` do not yet persist `coord.lat`/`coord.lon`. Created feature branch `feat/floating-chat-city-map` and tracking document.
- **L3 (2026-11-29)**: T1 committed (`fcbd260`, 89/89 pytest green). T2 committed (`d14684c`, Leaflet 1.9.4 + `@types/leaflet`, 67/67 Vitest green). T3 committed (`06c7cf1`, FloatingChat + Bento AntD layout + OSM tiles after screenshot inspection revealed CARTO now renders API-key watermarks; 69/69 Vitest + 22/22 Playwright `chat` & `layout` green).
- **L4 (2026-11-29)**: T4 independent read-only verification caught `@media (min-width: 768px)` guard needed on `.floating-chat-window-expanded .chat-layout-embedded` and `escapeHtml` defense-in-depth on `CityMap.tsx` tooltip. Fixed, added E2E assertion (`mainBox.width >= 260` on 360px mobile), re-verified Vitest 69/69 + Vite production build + Playwright mobile check 2/2. Known dev-only note: `e2e/dashboard.spec.ts:41` flags React StrictMode's `findDOMNode` warning from AntD `Tooltip` under `docker-compose.dev.yml` (dev Vite bundle); production build (`pnpm run build`) strips StrictMode dev warnings.
