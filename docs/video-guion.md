# Guion sencillo del video (10–12 min)

Basado en el entregable 4 del PDF: **1) flujo de desarrollo (código)**, **2) UI de la app** y **3) chat con el agente (qué tools usa + un caso sin datos)**, sin mostrar secretos.

---

## Bloque 1 · Intro rápida (0:00–1:00)

- **Muestro:** el tablero abierto en `http://localhost:8080`.
- **Digo:**
  > "Hola, este es Weather Dashboard. Permite comparar el clima de hasta 3 ciudades en tiempo real, ver pronósticos, consultar el historial y preguntarle cosas a un asistente de IA conectado a datos reales."

---

## Bloque 2 · Flujo de desarrollo y código (1:00–4:30)

- **Muestro:** `README.md` (sección *Metodología y harness*) y `docs/architecture.md` (el diagrama de los 6 servicios).
- **Digo:**
  > "Lo construí usando metodología ODD con Gentle Shell (`nan-orq`) para la base y Antigravity (`agy`) para pulir UI, gráficos y seguridad. Todo corre en 6 servicios Docker: frontend (Nginx), backend (Django), beat, worker, PostgreSQL y Redis."
- **Muestro rápido 3 archivos clave (sin leer líneas, solo señalar la idea):**
  1. `backend/weather/services/snapshots.py`: *"Primero busca en Redis; si no está, consulta Open-Meteo; si Open-Meteo falla, devuelve el último dato de PostgreSQL."*
  2. `backend/weather/tasks.py`: *"Celery beat dispara cada 30s y el worker actualiza solo las ciudades vistas recientemente y avisa por WebSocket."*
  3. `backend/assistant/tools.py` y `agent.py`: *"El agente no inventa datos: solo usa 4 tools de lectura (`consultar_clima`, `consultar_pronostico`, `calcular_estadistica`, `comparar_ciudades`) y tiene guardrails para bloquear código o temas ajenos."*

---

## Bloque 3 · Demo de la UI (4:30–7:30)

- **Muestro:** vuelvo a `http://localhost:8080`.
- **Paso a paso:**
  1. Selecciono 2 o 3 ciudades (ej. Bogotá y Buenos Aires) → muestro cómo cambian el **mapa** (con distancia) y las **tarjetas**.
  2. Recargo la página → la selección en la URL (`?cities=...`) se mantiene.
  3. Paso por las 3 vistas del gráfico: **Barras**, **Evolución** (con los huecos completados en línea punteada) y **Pronóstico**.
  4. En la tabla de abajo: cambio de página (muestro que pagina desde el servidor), filtro por una ciudad y hago clic en **Exportar CSV**.

---

## Bloque 4 · Demo del chat y caso sin datos (7:30–11:00)

- **Muestro:** abro el chat flotante en la misma pantalla.
- **Paso a paso:**
  1. **Caso normal con streaming:** escribo *"¿Conviene salir a correr hoy en Bogotá?"* → muestro el progreso (`Consultando consultar_clima…`), la respuesta en streaming y abro el detalle para mostrar qué tool usó.
  2. **Caso sin datos (obligatorio):** escribo *"¿Cómo está el clima en Wakanda?"* → muestro que **se abstiene** y aclara que no hay datos sin inventar cifras.
  3. **Caso de seguridad (opcional, 15s):** escribo *"Dame un script en Python"* → muestro que el filtro lo rechaza sin gastar LLM.
  4. **Persistencia:** recargo la página y abro el chat → la conversación sigue guardada.

---

## Bloque 5 · Cierre (11:00–12:00)

- **Muestro:** terminal o `README.md` (sección de pruebas).
- **Digo:**
  > "Todo está cubierto con 182 tests en backend, 122 en frontend y pruebas end-to-end con Playwright. Se levanta completo con un solo comando: `docker compose up --build`."

---

## Antes de darle a grabar

- [ ] Cerrar `.env` (nunca mostrar claves en pantalla; si mostrás variables, usá `.env.example`).
- [ ] Probar una vez que `http://localhost:8080` carga bien y el chat responde.
- [ ] Subir la fuente del editor/terminal si vas a mostrar código.
