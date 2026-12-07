# granos-copilot

> **Prototipo sobre una empresa ficticia.** La corredora, las personas, los productores y los documentos de ejemplo son inventados. Los datos de mercado y las normas que se usen son públicos y se citan con su fuente. Nada de lo que muestra este proyecto es una recomendación de inversión.

Copiloto con IA para la mesa comercial de una corredora de granos ficticia de Argentina. Resuelve tres pedidos del negocio con tres enfoques distintos:

| Pedido | Quién lo pide | Enfoque |
|--------|---------------|---------|
| P1 — Informe diario de mercado | Laura (comercial) | Automatización orquestada con n8n; la lógica de LLM vive en la API. |
| P2 — Asistente comercial | Laura y productores | Agente con tool calling + RAG sobre normas públicas. |
| P3 — Carga de confirmaciones | Martín (operaciones) | Extracción estructurada con validaciones y revisión humana. |

- Discovery de cada pedido: [`docs/discovery/`](docs/discovery/)
- Decisiones de arquitectura: [`docs/DECISIONS.md`](docs/DECISIONS.md)
- Riesgos y revisión de seguridad: [`docs/RISKS.md`](docs/RISKS.md)
- Evals con el proveedor real: [`evals/`](evals/)

**Estado:** fase C8, evals y riesgos. Evals con el proveedor real para el agente (29 casos con números exactos tomados de las tools y de `config/`), la extracción (33 documentos contra `labels.json`) y el informe (10 días de mercado), con umbrales y reanudación ante falta de cuota: ver [`evals/README.md`](evals/README.md) y el último resultado en [`evals/RESULTS.md`](evals/RESULTS.md). Revisión de seguridad con cada riesgo, su mitigación y lo que falta para producción en [`docs/RISKS.md`](docs/RISKS.md); los logs enmascaran CUIT y cortan textos largos. La fase C7 dejó la web (`/web`, Next.js). Cuatro páginas pensadas para la mesa: **Asistente** (`/chat`: respuesta en streaming, los pasos en castellano mientras trabaja, fuentes desplegables y 👍/👎 con comentario), **Informes** (`/informes`: historial y "generar el de hoy"), **Bandeja** (`/bandeja`: el documento a la izquierda y los datos propuestos a la derecha, con los dudosos resaltados y su evidencia al pasar el mouse; aprobar con Ctrl+Enter o rechazar con motivo) y **Uso** (`/uso`: consultas por día, % de 👍, comentarios de los 👎, informes y fallbacks, precisión por campo de la extracción, y tokens y latencia por función). La fase C6 dejó la extracción de confirmaciones con revisión humana (`POST /extractions`, ADR-003, ADR-012), la C5 el agente comercial (`POST /agent`, ADR-011), la C4 el RAG sobre normas (`POST /normas/ask`, ADR-010) y la C3 el informe diario por Telegram (`GET /brief/daily`, ver [`n8n/README.md`](n8n/README.md)).

> **Cómo leer los resultados de los evals.** El 100 % de la extracción no mide solo mejoras del modelo: en la fase C8 se corrigieron 9 etiquetas de `labels.json` que esperaban una moneda que el documento no dice (operaciones a fijar), y se ampliaron los marcadores del eval del agente que daban por mal respuestas correctas. Además, el set de confirmaciones es fácil: lo genera el mismo proyecto (`app/scripts/make_confirmations.py`) que lo etiqueta, con tres plantillas y mails parecidos entre sí. Con documentos reales de terceros hay que esperar resultados peores.

## Cómo correrlo

```bash
# API (Python 3.12+, uv)
cp .env.example .env          # completar las claves
uv sync
uv run uvicorn app.main:app --reload
uv run pytest                 # sin claves ni red: usa un proveedor falso

# Tests de base: Postgres + pgvector descartable en Docker (el test borra y recrea el esquema)
docker compose up -d db-test
uv run pytest                 # sin Docker, los tests de base se saltean localmente (en CI fallan)

# Migraciones a mano (el contenedor las corre solo al arrancar, ver "Deploy")
uv run alembic upgrade head   # usa DATABASE_URL_DIRECT, bajo el mismo lock que el contenedor

# Evals con el proveedor real (gastan cuota; nunca en CI). Ver evals/README.md
uv run python -m evals.run all

# Web
cd web
cp .env.example .env.local
npm install
npm run dev
```

### Deploy (API en Render, web en Vercel)

La API corre en Docker. Al arrancar, el contenedor aplica las migraciones pendientes bajo un lock de Postgres y después levanta uvicorn con un solo worker; si la migración falla, no arranca (ADR-015).

```bash
# Probar la imagen en local contra la base de .env (el puerto imita al de Render)
docker build -t granos-copilot-api .
docker run --rm --env-file .env -e PORT=10000 -p 10000:10000 --memory 512m granos-copilot-api
curl http://localhost:10000/health   # {"status":"ok"}
```

- **Render:** Dashboard > New > Blueprint con este repo ([`render.yaml`](render.yaml)). Pide los secretos: `DATABASE_URL`, `DATABASE_URL_DIRECT`, `DATABASE_URL_READONLY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY` (solo con Anthropic), `BRIEF_API_TOKEN` y `CORS_ORIGINS` (la URL de Vercel). El resto ya viene con valor, incluido `CLIENT_IP_HEADER=CF-Connecting-IP` para el límite de consultas por IP.
- **Vercel:** Root Directory `web`; variables `NEXT_PUBLIC_API_URL` y `API_URL` (la URL de Render) y `BRIEF_API_TOKEN` (la misma que en Render).
- **n8n** sigue local: en el nodo "Configuración" del workflow, `API_BASE_URL` pasa a ser la URL de Render.
- Render Free se duerme sin tráfico: la primera consulta tarda alrededor de un minuto. La web muestra "despertando el servidor" mientras tanto.

### Usuario de solo lectura (herramientas del agente)

Las herramientas del agente (`POST /agent`) leen la base con un usuario que solo puede hacer `SELECT` sobre las tablas y vistas que necesitan. La migración 0004 crea el rol de grupo `granos_readonly` (sin login) con esos permisos; el usuario con contraseña se crea a mano, una vez por base, porque una contraseña no va en una migración:

```sql
-- en la consola SQL de Neon (o con psql y DATABASE_URL_DIRECT), después de `alembic upgrade head`
CREATE ROLE granos_agent LOGIN PASSWORD '<contraseña larga y aleatoria>' IN ROLE granos_readonly;
ALTER ROLE granos_agent SET default_transaction_read_only = on;
ALTER ROLE granos_agent SET statement_timeout = '3s';
```

Después, en `.env` (y en Render), `DATABASE_URL_READONLY` es la URL **pooled** de Neon con ese usuario: la misma que `DATABASE_URL`, cambiando usuario y contraseña. Para la contraseña: `uv run python -c "import secrets; print(secrets.token_urlsafe(32))"`.

Sin `DATABASE_URL_READONLY` (desarrollo), las herramientas usan `DATABASE_URL`, pero igual corren en transacciones `READ ONLY` con `statement_timeout` de 3 s. En Render, levantar uvicorn con `--proxy-headers` para que el límite de preguntas por IP vea la IP del cliente y no la del proxy.

## Web

```bash
cd web
cp .env.example .env.local   # NEXT_PUBLIC_API_URL, API_URL y BRIEF_API_TOKEN (el mismo de la API)
npm install
npm run dev                  # http://localhost:3000
npm test                     # tests de lib/ (node --test, sin red)
```

El navegador llama a la API directo (agregá el origen de la web a `CORS_ORIGINS`). Solo "Generar el de hoy" pasa por un route handler de Next (`POST /api/informes/hoy`), que agrega `BRIEF_API_TOKEN` del lado del servidor: el token nunca llega al navegador (ADR-013). En Vercel, `BRIEF_API_TOKEN` y `API_URL` van como variables de entorno sin el prefijo `NEXT_PUBLIC_`.

Endpoints que usa la web además de los de cada fase: `POST /feedback` (👍/👎 de una respuesta), `GET /metrics/usage`, `GET /briefs` (historial, solo lectura), `GET /productores?q=` (para elegir el productor en la bandeja) y `GET /extractions/{id}/pdf` (el PDF original, solo mientras está pendiente de revisión).

## Carga de confirmaciones (P3)

```bash
# Extraer (queda en pendiente_revision)
curl -F "archivo=@data/confirmaciones/conf_A01.pdf;type=application/pdf" http://localhost:8000/extractions
curl -F "texto=Te confirmo 300 tn de soja a fijar, entrega mayo, productor Los Talas." http://localhost:8000/extractions

# Revisar
curl "http://localhost:8000/extractions?estado=pendiente_revision"
curl http://localhost:8000/extractions/<id>                       # texto fuente + campos con evidencia y alertas
curl -X POST http://localhost:8000/extractions/<id>/approve -H "Content-Type: application/json" -d '{...valores finales...}'
curl -X POST http://localhost:8000/extractions/<id>/reject -H "Content-Type: application/json" -d '{"revisado_por": "...", "motivo": "..."}'

# Calidad: precisión por campo según las correcciones reales y tiempo medio de revisión
curl http://localhost:8000/metrics/extraction
```

El set de evaluación está en [`data/confirmaciones/`](data/confirmaciones/): 25 PDF en tres formatos y 8 mails, **todos ficticios**, con los valores correctos en `labels.json`. Incluye casos difíciles a propósito: fechas en distintos formatos, toneladas con punto de miles, moneda implícita, un precio faltante, un productor que no existe y otro ambiguo, un precio fuera de rango, una entrega anterior al cierre y dos documentos con prompt injection. Se regenera igual con `uv run python -m app.scripts.make_confirmations` (necesita las dependencias de desarrollo).

Todavía no hay autenticación: `revisado_por` es texto libre (ver ADR-012, "Resignamos"). `POST /extractions` comparte con `/agent` el límite de pedidos por IP.

## Datos y cargas

Todas las cargas son idempotentes (upsert): correrlas dos veces deja la base igual.

```bash
uv run python -m app.ingest pizarra              # baja la pizarra de granos.ar a data/precios.csv
uv run python -m app.ingest precios data/precios.csv
uv run python -m app.ingest futuros-a3           # ajustes de futuros A3 del día (correr después del cierre)
uv run python -m app.ingest estimaciones         # CSV del MAGyP en data/raw/ (soja, maíz, trigo, girasol)
uv run python -m app.ingest demo                 # 40 productores y 400 operaciones FICTICIOS, semilla fija
uv run python -m app.ingest check                # chequeos de calidad; sale con código 1 si alguno falla
uv run python -m app.ingest normas data/normas/  # normas en PDF -> chunks + embeddings (RAG); retomable
```

`normas` lee los metadatos de cada PDF de [`data/normas/FUENTES.md`](data/normas/FUENTES.md) (los PDF no se versionan: bajalos de la URL de cada entrada). Si se agota la cuota de embeddings, sale con código 3: volvé a correrlo y sigue con los chunks pendientes. Un PDF sin cambios no se re-procesa.

| Dato | Fuente | Tipo |
|------|--------|------|
| Pizarra Rosario (ARS/t) | [granos.ar](https://granos.ar) (fuente declarada: Consiagro / CAC Rosario) | Real, público |
| Futuros Rosario (USD/t, ajuste) | A3 Mercados, API del entorno reMarkets | Real, verificado contra los ajustes oficiales |
| Estimaciones agrícolas | MAGyP, datos abiertos "Estimaciones agrícolas" | Real, público |
| Productores y operaciones | Generados (`app/ingest/demo.py`): razón social con "Demo", CUIT con prefijo 99 | **Ficticio** |
| Confirmaciones de venta (PDF y mails) | Generadas (`app/scripts/make_confirmations.py`), con productores de la cartera demo y compradores inventados con "Demo" | **Ficticio** |
| Mermas por humedad, contratos de futuros | Normas CABC y reglamentos Matba Rofex, con página (`config/`) | Real, público |
| Textos de normas para el RAG | Normas de calidad publicadas por la Cámara Arbitral de la Bolsa de Cereales y reglamentos de Matba Rofex (PDF públicos, ver `data/normas/FUENTES.md`) | Real, público |

Precios pizarra: datos de [granos.ar](https://granos.ar). Los precios publicados con errores evidentes se excluyen con registro en `config/precios_excluidos.yaml`; no se corrigen. Las decisiones de fuentes y calidad están en los ADR-004 a ADR-008; la de tablas y citas del RAG, en el ADR-010.

## English summary

Portfolio prototype (Forward Deployed Engineer style): an AI copilot for the trading desk of a **fictional** Argentine grain brokerage. It tackles three business requests with three approaches: an n8n-orchestrated daily market report (LLM logic in the API), a tool-calling + RAG assistant that never does math or free-form SQL itself, and structured extraction of sales confirmations with mandatory human review. Stack: Python/FastAPI, Postgres + pgvector (Neon), Gemini or Anthropic, Next.js, n8n — all on free tiers. Status: phase C8 — hand-run evals against the real provider (`python -m evals.run`): 29 agent cases whose expected numbers are resolved from the tools and `config/` at scoring time, 33 labeled confirmations (field accuracy, prompt-injection resistance) and 10 replayed market days for the brief; thresholds in `evals/thresholds.yaml`, exit code 1 on failure, resumable cache under quota limits. Caveat: the 100 % extraction score partly reflects fixing 9 wrong currency labels and widening over-strict agent markers, and the synthetic set is easy (generated and labeled by this project); expect lower numbers on real third-party documents. A risk register (`docs/RISKS.md`) lists probability, impact, implemented mitigation with its file and production gaps; log records mask CUIT-shaped numbers and truncate long text, and SQL errors never carry bound parameters. Phase C7 — Next.js web app (`/web`): streaming chat with plain-language progress steps, collapsible sources and thumbs up/down feedback; brief history with a "generate today's" button behind a server-side route handler that holds the bearer token; a review inbox with the original document next to the proposed fields (doubtful ones highlighted, evidence on hover, Ctrl+Enter to approve); and a usage page for business follow-ups (questions per day, % thumbs up, negative comments, brief fallbacks, extraction field precision, tokens and latency per feature). Every page handles Render's cold start and Gemini quota errors. Phase C6 — sales confirmation intake (`POST /extractions`, PDF up to 2 MB or e-mail text): structured extraction where every field carries the literal fragment it came from; code empties any field whose evidence is not in the text or disagrees with the value, resolves the producer against the database (never guessing), checks catalog, tons, price band and dates, and flags prompt-injection sentences, which never change state or values. Everything stays `pendiente_revision` until a person approves (operation + per-field corrections in one transaction) or rejects; `GET /metrics/extraction` reports field precision from real corrections. Synthetic, fictional eval set of 33 documents with labels in `data/confirmaciones/`. Phase C5 — tool-calling commercial assistant (`POST /agent`, SSE): six deterministic tools (prices, producer position with never-guess name resolution, moisture shrink from the official tables, illustrative futures hedge, regulations search, MAGyP crop stats) run under a read-only DB role with a 3 s statement timeout; every number in the final answer must appear in a tool result (one retry, then removed), advice phrasing is refused, runs and steps are logged, identical questions are cached for 10 minutes and requests are rate-limited per IP in Postgres. Phase C4 delivered RAG over public regulations (`POST /normas/ask`, SSE): pgvector search with a grain filter and a calibrated relevance floor, answers grounded only in retrieved passages, and a citation check that strips any citation not pointing at a retrieved passage; table text is flagged and shrink values come from `config/`, not from RAG (ADR-010). Phase C3 delivered the daily market brief (`GET /brief/daily`, bearer-token protected): a deterministic price snapshot, an LLM-written comment checked by a guardrail that rejects any number not in the data (one retry, then a template fallback), stored once per day, delivered by an n8n workflow via Telegram. Phase C2 delivered the data model, idempotent loaders and data-quality checks.
