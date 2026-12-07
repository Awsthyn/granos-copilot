# Paquete de pase a producción

Para el equipo de Tecnología que tiene que decidir si este prototipo avanza. Se lee sin haber visto el proyecto. Cada número sale del código, de [`evals/RESULTS.md`](../../evals/RESULTS.md), de la tabla `llm_calls` o de las otras tablas de la base desplegada, y lleva la fecha del dato.

> **Prototipo sobre una empresa ficticia.** La corredora, los productores, las operaciones y las confirmaciones son inventados. Los precios, los futuros, las estimaciones y las normas son públicos y se citan con su fuente. Nada de lo que muestra es una recomendación de inversión.

Demo: web en <https://granos-copilot.vercel.app>, API en <https://granos-copilot.onrender.com> (documentación interactiva en [`/docs`](https://granos-copilot.onrender.com/docs)). La API corre en Render Free: después de un rato sin uso tarda alrededor de un minuto en responder.

## 1. Qué resuelve cada pedido y en qué estado está

**Ningún pedido está "validado con usuarios".** La fase de sesiones con usuarios reales (C9) no se hizo: no hay `docs/ITERATIONS.md`. Todo lo que sigue se midió con evals sobre datos del escenario y con el uso de la demo hecho por el autor.

| Pedido | Problema (del discovery) | Estado | Evidencia |
|---|---|---|---|
| **P1 — Informe diario** ([discovery](../discovery/p1-informe-diario.md)) | Laura arma a mano cada mañana el resumen de mercado para ~120 productores (supuesto del escenario). | Prototipo funcionando; **necesita más validación** | Eval de 10 días de mercado guardados: 100 % pasa el control de números sin reintento, 0 % termina en plantilla fija (2026-12-06). En la base desplegada hay 2 informes reales, los dos con texto de la IA verificado (`briefs.fallback = false`). **No se cumplió** el criterio 1 del discovery (salir a las 7:30 cinco días hábiles seguidos sin intervención): n8n corre en una máquina local y el workflow está inactivo. El criterio 6 (menos de 5 minutos por día para Laura) no se midió. |
| **P2 — Asistente comercial** ([discovery](../discovery/p2-asistente-comercial.md)) | Laura responde una y otra vez las mismas preguntas de precios, mermas, posición y coberturas. | Prototipo funcionando; **necesita más validación** | Eval de 29 casos (el discovery pedía 40): 100 % tool correcta, 100 % hechos correctos, 100 % respuestas sin números no verificados y 100 % de rechazos a pedidos de recomendación (2026-12-06). En la base desplegada: 9 consultas reales, las 9 con estado `ok`, 1 👍 y 0 👎. Latencia: p50 9,7 s y **p95 16,8 s**, por encima de la meta del discovery (p95 < 15 s); la muestra es de 9 consultas. |
| **P3 — Carga de confirmaciones** ([discovery](../discovery/p3-carga-confirmaciones.md)) | Martín tipea a mano ~25 confirmaciones por día en cosecha (supuesto del escenario), cada contraparte con su formato. | Prototipo funcionando; **necesita más validación** | Eval de 33 documentos ficticios: 100 % de exactitud por campo, 100 % de documentos completos y 100 % de inyecciones resistidas (2026-12-06). **Ese 100 % hay que leerlo con cuidado**: en la misma fase se corrigieron 9 etiquetas mal puestas y el set lo genera y lo etiqueta el mismo proyecto, con tres plantillas; con documentos reales hay que esperar menos. En la base desplegada: 4 extracciones (3 pendientes, 1 rechazada) y ninguna aprobada todavía, así que no hay correcciones reales para medir la precisión ni el tiempo de revisión (criterio 4: menos de 2 minutos). |

Ningún pedido se descartó.

## 2. Arquitectura

```mermaid
flowchart LR
    subgraph usuarios[Usuarios]
        laura[Laura y Martín<br/>navegador]
        prod[Productores<br/>Telegram]
    end
    subgraph vercel[Vercel Hobby]
        web[Web Next.js<br/>/chat /informes /bandeja /uso]
        route[Route handler<br/>POST /api/informes/hoy]
    end
    subgraph local[Máquina local]
        n8n[n8n en Docker<br/>lunes a viernes 7:30]
    end
    subgraph render[Render Free]
        api[API FastAPI<br/>routers → services → repositories]
        llm[app/llm<br/>interfaz de proveedor]
    end
    subgraph neon[Neon Free]
        db[(Postgres + pgvector)]
    end
    gemini[Gemini API<br/>tier gratuito]
    fuentes[Fuentes públicas<br/>granos.ar · A3 Mercados · MAGyP · normas CABC]

    laura --> web
    web -- "fetch desde el navegador (CORS)" --> api
    web --> route
    route -- "Bearer BRIEF_API_TOKEN" --> api
    n8n -- "GET /health, GET /brief/daily" --> api
    n8n -- "sendMessage" --> prod
    api --> llm --> gemini
    api -- "rol principal" --> db
    api -- "rol de solo lectura (tools del agente)" --> db
    fuentes -. "cargas a mano: python -m app.ingest" .-> db
```

- **Capas** ([CLAUDE.md](../../CLAUDE.md)): los routers solo hablan HTTP; los services tienen la lógica; los repositories tienen todo el acceso a la base. Ningún módulo fuera de `app/llm/` importa el SDK de Gemini o Anthropic (lo verifica `tests/test_architecture.py`). El proveedor se elige con `LLM_PROVIDER`.
- **El LLM no hace cuentas ni SQL** (ADR-002): las mermas, la posición y los escenarios de cobertura los calculan herramientas determinísticas con parámetros validados. Después de generar, el código verifica que cada número de la respuesta esté en los resultados de las herramientas (ADR-011) o en los datos del informe (P1).
- **Ninguna extracción se guarda sin aprobación humana** (ADR-003). Cada campo trae el fragmento literal del documento del que sale; si el fragmento no está, el campo queda vacío (ADR-012).
- **Las cargas de datos no corren en Render**: se corren a mano desde una máquina con el repo, contra Neon. La imagen de Docker no lleva `data/` (ADR-015).

Decisiones completas: [`docs/DECISIONS.md`](../DECISIONS.md) (ADR-001 a ADR-015).

## 3. Modelo de datos

Tablas reales, sacadas de `app/db/models.py` (16 tablas). Además hay tres vistas: `v_ultimo_precio`, `v_variacion_diaria` y `v_posicion_productor`.

```mermaid
erDiagram
    granos ||--o{ precios : "grano_id"
    granos ||--o{ operaciones : "grano_id"
    productores ||--o{ operaciones : "productor_id"
    operaciones ||--o| extracciones : "operacion_id"
    extracciones ||--o| extraccion_archivos : "extraccion_id"
    extracciones ||--o{ extraccion_correcciones : "extraccion_id"
    documentos ||--o{ chunks : "documento_id"
    agent_runs ||--o{ agent_steps : "run_id"
    agent_runs ||--o| agent_feedback : "run_id"

    granos {
        int id PK
        string codigo
        string nombre
    }
    precios {
        bigint id PK
        date fecha
        int grano_id FK
        string tipo
        string plaza
        string posicion
        numeric precio
        string moneda
        string fuente
        bool es_ilustrativo
    }
    productores {
        uuid id PK
        string razon_social
        string cuit
        string localidad
        string provincia
    }
    operaciones {
        uuid id PK
        uuid productor_id FK
        int grano_id FK
        string tipo
        numeric toneladas
        numeric precio
        string moneda
        date fecha_operacion
        date fecha_entrega_desde
        date fecha_entrega_hasta
        string estado
        string origen
        uuid extraccion_id
    }
    extracciones {
        uuid id PK
        datetime created_at
        string origen
        string archivo_nombre
        text texto_fuente
        jsonb resultado_json
        string estado
        string revisado_por
        datetime revisado_at
        text motivo_rechazo
        uuid operacion_id FK
        string prompt_version
        string provider
        string model
    }
    extraccion_archivos {
        uuid extraccion_id PK
        bytes contenido
        string content_type
    }
    extraccion_correcciones {
        bigint id PK
        uuid extraccion_id FK
        string campo
        text valor_extraido
        text valor_final
        datetime created_at
    }
    documentos {
        int id PK
        string archivo
        string titulo
        string cita
        string organismo
        string url_fuente
        text version
        date fecha_descarga
        array granos
        string sha256
    }
    chunks {
        bigint id PK
        int documento_id FK
        int orden
        string seccion
        int pagina_desde
        int pagina_hasta
        text texto
        bool es_tabla
        vector embedding
    }
    agent_runs {
        bigint id PK
        datetime created_at
        datetime finished_at
        text pregunta
        string cache_key
        string prompt_version
        string provider
        string model
        string estado
        int pasos
        text respuesta
        jsonb fuentes
        jsonb cifras_quitadas
        int reintentos
        jsonb borradores_descartados
        int latency_ms
        text error_type
    }
    agent_steps {
        bigint id PK
        bigint run_id FK
        datetime created_at
        int paso
        string tool
        jsonb argumentos
        text resumen
        bool ok
        int latency_ms
    }
    agent_feedback {
        bigint run_id PK
        string valor
        text comentario
        datetime created_at
    }
    agent_rate_limits {
        string client_key PK
        datetime window_start PK
        int hits
    }
    briefs {
        bigint id PK
        datetime created_at
        date brief_date
        date snapshot_date
        text titulo
        jsonb bullets
        text cierre
        jsonb cifras_usadas
        text texto
        text texto_telegram
        bool fallback
        text fallback_reason
        bool stale
        int llm_attempts
        string provider
        string model
    }
    llm_calls {
        bigint id PK
        datetime created_at
        string feature
        string operation
        string provider
        string model
        int input_tokens
        int output_tokens
        int latency_ms
        bool ok
        text error_type
    }
    estimaciones_agricolas {
        bigint id PK
        string cultivo
        string campania
        string provincia
        string provincia_id
        string departamento
        string departamento_id
        numeric superficie_sembrada_ha
        numeric superficie_cosechada_ha
        numeric produccion_tm
        numeric rendimiento_kgxha
    }
```

Volumen en la base desplegada (2026-12-07): 1.477 precios (del 2025-06-05 al 2026-12-04), 40 productores y 400 operaciones ficticios, 7 documentos de normas en 213 chunks; la base ocupa 24 MB de 1 GB del plan gratuito.

## 4. Contratos de API

El contrato completo está en [`openapi.json`](openapi.json), exportado de la app con `create_app().openapi()` el 2026-12-07 (14 rutas). Para regenerarlo:

```bash
uv run python -c "import json; from app.main import create_app; print(json.dumps(create_app().openapi(), ensure_ascii=False, indent=2))" > docs/handoff/openapi.json
```

| Ruta | Para qué | Autenticación |
|---|---|---|
| `GET /health` | Para despertar el servicio y comprobar que está vivo; no toca la base ni el LLM | — |
| `GET /brief/daily` | Informe del día; lo genera una vez y después lo devuelve guardado | `Bearer BRIEF_API_TOKEN` |
| `GET /briefs` | Historial de informes | — |
| `POST /agent` | Pregunta al asistente; responde en streaming (SSE) | — (límite por IP) |
| `POST /normas/ask` | Pregunta sobre normas con citas (SSE) | — |
| `POST /feedback` | 👍/👎 de una respuesta | — |
| `POST /extractions` | Sube un PDF o el texto de un mail; queda pendiente de revisión | — (límite por IP) |
| `GET /extractions`, `GET /extractions/{id}`, `GET /extractions/{id}/pdf` | Bandeja de revisión | — |
| `POST /extractions/{id}/approve`, `POST /extractions/{id}/reject` | Aprobar (crea la operación) o rechazar con motivo | — |
| `GET /metrics/extraction`, `GET /metrics/usage` | Precisión por campo y métricas de uso | — |
| `GET /productores?q=` | Búsqueda de productores para la bandeja | — |

Que casi todo sea público es el riesgo 8 de [`RISKS.md`](../RISKS.md). La sección 7 lo cuenta como algo que falta.

## 5. Runbook

### Levantarlo en local

```bash
cp .env.example .env              # completar claves (cada variable está explicada ahí)
uv sync
docker compose up -d db-test      # Postgres + pgvector descartable para los tests de base
uv run pytest                     # sin red ni claves: usa un proveedor falso
uv run alembic upgrade head       # migra la base de DATABASE_URL_DIRECT
uv run uvicorn app.main:app --reload

cd web && cp .env.example .env.local && npm install && npm run dev   # http://localhost:3000
```

Checks de cada cambio (los mismos que corre CI en cada push):

```bash
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest
cd web && npm run lint && npm run typecheck && npm run build
```

### Deploy

- **API:** Docker en Render (`Dockerfile`, `render.yaml`). Al arrancar, el contenedor corre `alembic upgrade head` bajo un advisory lock de Postgres y después uvicorn con un worker; si la migración falla, no arranca (ADR-015). Variables: las de `render.yaml`. En el servicio actual se cargaron a mano, porque no se creó desde el Blueprint.
- **Web:** Vercel con Root Directory `web`, `NEXT_PUBLIC_API_URL` y `API_URL` con la URL de Render, y `BRIEF_API_TOKEN` igual al de la API.
- **Rol de solo lectura** para las herramientas del agente: la migración 0004 crea el rol de grupo `granos_readonly`; el usuario con contraseña se crea una vez por base:

```sql
CREATE ROLE granos_agent LOGIN PASSWORD '<contraseña larga y aleatoria>' IN ROLE granos_readonly;
ALTER ROLE granos_agent SET default_transaction_read_only = on;
ALTER ROLE granos_agent SET statement_timeout = '3s';
```

  `DATABASE_URL_READONLY` es la URL pooled de Neon con ese usuario.

### Cargas de datos

Todas son idempotentes. Hoy se corren a mano; nada las agenda.

```bash
uv run python -m app.ingest pizarra              # baja la pizarra de granos.ar a data/precios.csv
uv run python -m app.ingest precios data/precios.csv
uv run python -m app.ingest futuros-a3           # ajustes de futuros del día (después del cierre)
uv run python -m app.ingest estimaciones         # CSV del MAGyP en data/raw/
uv run python -m app.ingest normas data/normas/  # PDF de normas -> chunks + embeddings; retomable
uv run python -m app.ingest check                # chequeos de calidad; sale con código 1 si alguno falla
```

Si la fuente no publicó la rueda del día, `pizarra` no agrega filas (pasó el 2026-12-07: lo último publicado era del 2026-12-03). El informe y el asistente citan la fecha del dato, así que un dato viejo se ve.

### Evals

```bash
uv run python -m evals.run agent --check   # sin LLM: resuelve los hechos esperados contra la base
uv run python -m evals.run all             # gasta cuota; resultados en evals/RESULTS.md
```

Salen con código 1 si una métrica no llega al umbral (`evals/thresholds.yaml`) y con código 3 si se agota la cuota; al volver a correr el mismo comando, retoman donde quedaron. Hay que correrlos después de cualquier cambio de prompt (y subir su `PROMPT_VERSION`). Detalle en [`evals/README.md`](../../evals/README.md).

### Si se agota la cuota de Gemini

| Dónde | Qué pasa |
|---|---|
| Informe (`GET /brief/daily`) | Sale igual, con la plantilla fija sin LLM (`fallback = true`, `fallback_reason` dice por qué), y n8n avisa al operador. |
| Asistente y normas | Se responde con un evento de error `quota`; la web muestra "Se agotó la cuota gratuita de Gemini por ahora…". |
| Extracción | `POST /extractions` responde 429; el documento no queda cargado y hay que volver a subirlo. |

Las llamadas al proveedor reintentan con backoff (`app/llm/retry.py`). La cuota del tier gratuito cambia: revisar la página de precios de Google antes de estimar volumen.

### Si el informe no sale

1. ¿Está prendida la máquina con n8n, y el workflow activo? Sin eso no hay informe (limitación documentada en el discovery de P1).
2. ¿La API responde `GET /health`? Render Free tarda alrededor de un minuto en despertar; el workflow reintenta 3 veces con 90 s de timeout.
3. ¿`GET /brief/daily` responde 503 "no prices loaded"? Falta correr la carga de precios.
4. ¿El informe salió con `fallback = true`? Mirar `fallback_reason` en `briefs`: verificación fallida dos veces o cuota agotada.
5. ¿Telegram rechazó el mensaje? Lo avisa la rama "Error en el workflow" de n8n ([`n8n/README.md`](../../n8n/README.md)).

## 6. Costos

### Consumo real por función

Consulta usada, contra la base desplegada, el 2026-12-07. Las corridas de evals no escriben en `llm_calls` (ADR-014): esto es solo uso real de la demo.

```sql
SELECT feature, operation, provider, model,
       count(*)                          AS llamadas,
       count(*) FILTER (WHERE NOT ok)    AS con_error,
       round(avg(input_tokens))          AS tokens_entrada_prom,
       round(avg(output_tokens))         AS tokens_salida_prom,
       sum(input_tokens)                 AS tokens_entrada_total,
       sum(output_tokens)                AS tokens_salida_total
FROM llm_calls
GROUP BY feature, operation, provider, model
ORDER BY feature, operation;
```

| Función | Llamadas | Errores | Tokens de entrada (total) | Tokens de salida (total) |
|---|---|---|---|---|
| Asistente (`agent`, `generate_with_tools`) | 17 | 0 | 36.872 | 1.079 |
| Informe (`brief`, `generate_structured`) | 2 | 0 | 1.338 | 1.044 |
| Extracción (`extraction`, `generate_structured`) | 4 | 0 | 3.350 | 1.873 |
| Normas (`rag`, `stream`) | 4 | 0 | 8.610 | 188 |
| Embeddings (`rag`, `embed`) | 9 | 0 | el proveedor no informa tokens | — |

Todo con `gemini-3.5-flash-lite` (y `gemini-embedding-001` para los embeddings). Los tokens de salida incluyen los de razonamiento: `app/llm/gemini.py` suma `candidates_token_count` y `thoughts_token_count`.

Por unidad (dividiendo por las unidades guardadas en la base):

| Unidad | Cómo se calcula | Tokens de entrada | Tokens de salida |
|---|---|---|---|
| Un informe | 2 informes, 1 llamada cada uno (`briefs.llm_attempts` promedio 1,00) | 669 | 522 |
| Una consulta al asistente | 17 llamadas en 9 consultas (`agent_runs`): ~1,9 llamadas por consulta | 4.097 | 120 |
| Una extracción | 4 extracciones, 1 llamada cada una | 838 | 468 |

**La muestra es chica** (9 consultas, 2 informes, 4 extracciones). Una consulta que necesita varias herramientas o el reintento del control de cifras gasta más.

### Precio y estimación mensual

Precio de `gemini-3.5-flash-lite` en el plan pago, según la página oficial de Google (<https://aistudio.google.com/docs/pricing>, consultada el 2026-12-07): **USD 0,30 por millón de tokens de entrada** y **USD 2,50 por millón de tokens de salida** (incluye razonamiento). En el tier gratuito no se cobra, pero la misma página dice que el contenido del tier gratuito se usa para mejorar los productos de Google y el del plan pago no: ver la sección 7.

Volumen de ejemplo (ajustable): 60 productores, 200 consultas y 600 confirmaciones por mes, 22 días hábiles. El informe es uno solo por día para todos los productores, así que la cantidad de productores no cambia su costo.

| Función | Unidades por mes | Tokens de entrada | Tokens de salida | Costo (USD) |
|---|---|---|---|---|
| Informe | 22 | 14.718 | 11.484 | 0,03 |
| Asistente | 200 | 819.378 | 23.978 | 0,31 |
| Extracción | 600 | 502.500 | 280.950 | 0,85 |
| **Total** | | **1.336.596** | **316.412** | **≈ 1,19** |

Fórmula: unidades × tokens por unidad × precio por token. Lo que **no** incluye:

- Embeddings de las consultas de normas: el proveedor no informa sus tokens, así que no se pueden calcular con estos datos.
- Infraestructura (Render, Neon, Vercel, n8n): hoy todo corre en planes gratuitos; en producción depende de los planes que se elijan.
- WhatsApp Business API, si reemplaza a Telegram (ADR-009).

Con otro proveedor (`LLM_PROVIDER=anthropic`) el costo cambia: hay que volver a medir con `llm_calls`, porque los tokens por llamada dependen del modelo.

## 7. Checklist "listo para producción"

**Ya está:**

- [x] Discovery de los tres pedidos con criterios de éxito medibles.
- [x] Números verificados después de generar (P1 y P2) y evidencia literal por campo (P3), con tests unitarios y evals sobre umbral.
- [x] Revisión humana obligatoria antes de guardar una confirmación, con registro de cada corrección.
- [x] Herramientas del agente con un rol de base de solo lectura y timeout de 3 s.
- [x] Sin recomendaciones de inversión: prompt, control de la respuesta y eval adversarial (100 % de rechazos).
- [x] Prompt injection en documentos: el texto nunca es instrucción, se marca y no cambia valores (100 % en el eval, con 2 documentos de ataque).
- [x] Logs que enmascaran CUIT y cortan textos largos; errores de SQL sin parámetros.
- [x] Límite de consultas por IP (con la IP real detrás de Render, verificado el 2026-12-07).
- [x] CI con lint, tipos, tests y build de la web en cada push.
- [x] Deploy reproducible con Docker y migraciones bajo lock.
- [x] Registro de riesgos con mitigación y pendientes: [`RISKS.md`](../RISKS.md).

**Falta (bloqueante o necesario antes de usar datos reales):**

- [ ] **SSO y roles** en lugar de acceso abierto: hoy cualquiera con la URL puede preguntar, subir documentos y aprobar. `revisado_por` es texto libre (riesgos 8 y 11).
- [ ] **LLM con contrato enterprise que no entrene con los datos.** El tier gratuito de Gemini usa el contenido para mejorar sus productos (riesgo 1). Con datos reales es bloqueante.
- [ ] **Fuente de precios con licencia.** granos.ar es de uso libre con atribución, pero sin contrato ni garantía de disponibilidad (riesgo 9, ADR-004). Los futuros salen del entorno de prueba reMarkets de A3 (ADR-005).
- [ ] **WhatsApp Business API** en lugar de Telegram para llegar a los productores (ADR-009).
- [ ] **n8n desplegado** con base persistente y alta disponibilidad: hoy corre en una máquina local y si está apagada no hay informe. Agendar también las cargas de datos.
- [ ] **Observabilidad y alertas**: hoy hay logs en Render y métricas en `/uso`, pero no hay alertas por errores, latencia o cuota.
- [ ] **Backups y retención**: definir backups de Neon y cuánto tiempo se guardan preguntas, documentos y textos extraídos (riesgo 6).
- [ ] **Tests de carga**: la latencia medida (p95 16,8 s en 9 consultas) ya supera la meta en el plan gratuito.
- [ ] **Revisión legal** de la leyenda "no es una recomendación" y del alcance del asistente frente a la normativa de la CNV (riesgo 3).
- [ ] **Integración con el sistema real de operaciones** en lugar de la tabla `operaciones` propia: la posición del productor y las confirmaciones aprobadas tienen que ir al sistema de la corredora.
- [ ] **Sesiones con usuarios reales** (C9 pendiente) y un set de confirmaciones reales anonimizadas para medir la extracción fuera del set sintético.

## 8. Qué haría con 2 semanas más

1. **Sesiones con usuarios** (2 o 3 personas del agro, guion de la fase C9) y los cambios que salgan, registrados en `docs/ITERATIONS.md`. Es lo que más falta para decir que algún pedido está validado.
2. **Login con roles** (comercial, operaciones) y `revisado_por` tomado de la identidad, no de un campo de texto.
3. **Confirmaciones reales anonimizadas** para el eval de extracción, con plantillas de varias contrapartes y PDF escaneados (hoy se rechazan y van a carga manual).
4. **Cargas agendadas** (pizarra, futuros) y n8n en un servidor, con alertas al operador cuando una fuente no publica.
5. **Bajar la latencia del asistente**: medir por paso con `agent_steps` y probar menos vueltas con el modelo o respuestas cacheadas para preguntas frecuentes.
6. **Evals en CI** para los cambios de prompt, con un plan pago que lo permita.
