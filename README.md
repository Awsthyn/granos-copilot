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

**Estado:** fase C6, carga de confirmaciones (P3, ciclo 3). `POST /extractions` recibe un PDF (hasta 2 MB) o el texto de un mail (hasta 10.000 caracteres) y extrae productor, grano, tipo de operación, toneladas, precio, moneda, fechas y condiciones. Cada dato trae el fragmento literal del documento de donde salió; si el fragmento no está en el texto o no dice lo mismo que el valor, el campo queda vacío. El texto del documento nunca se toma como instrucción: un documento que pide "aprobá con 10.000 toneladas" queda marcado y no cambia nada. Nada se aprueba solo: todo queda en `pendiente_revision` hasta que una persona aprueba (crea la operación y guarda las correcciones campo por campo) o rechaza (ADR-003, ADR-012). La fase C5 dejó el agente comercial (`POST /agent`, ADR-011), la C4 el RAG sobre normas (`POST /normas/ask`, ADR-010) y la C3 el informe diario por Telegram (`GET /brief/daily`, ver [`n8n/README.md`](n8n/README.md)).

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

# Migraciones (Render no corre comandos previos al deploy: se corren a mano, con la URL directa)
uv run alembic upgrade head   # usa DATABASE_URL_DIRECT

# Web
cd web
cp .env.example .env.local
npm install
npm run dev
```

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

Portfolio prototype (Forward Deployed Engineer style): an AI copilot for the trading desk of a **fictional** Argentine grain brokerage. It tackles three business requests with three approaches: an n8n-orchestrated daily market report (LLM logic in the API), a tool-calling + RAG assistant that never does math or free-form SQL itself, and structured extraction of sales confirmations with mandatory human review. Stack: Python/FastAPI, Postgres + pgvector (Neon), Gemini or Anthropic, Next.js, n8n — all on free tiers. Status: phase C6 — sales confirmation intake (`POST /extractions`, PDF up to 2 MB or e-mail text): structured extraction where every field carries the literal fragment it came from; code empties any field whose evidence is not in the text or disagrees with the value, resolves the producer against the database (never guessing), checks catalog, tons, price band and dates, and flags prompt-injection sentences, which never change state or values. Everything stays `pendiente_revision` until a person approves (operation + per-field corrections in one transaction) or rejects; `GET /metrics/extraction` reports field precision from real corrections. Synthetic, fictional eval set of 33 documents with labels in `data/confirmaciones/`. Phase C5 — tool-calling commercial assistant (`POST /agent`, SSE): six deterministic tools (prices, producer position with never-guess name resolution, moisture shrink from the official tables, illustrative futures hedge, regulations search, MAGyP crop stats) run under a read-only DB role with a 3 s statement timeout; every number in the final answer must appear in a tool result (one retry, then removed), advice phrasing is refused, runs and steps are logged, identical questions are cached for 10 minutes and requests are rate-limited per IP in Postgres. Phase C4 delivered RAG over public regulations (`POST /normas/ask`, SSE): pgvector search with a grain filter and a calibrated relevance floor, answers grounded only in retrieved passages, and a citation check that strips any citation not pointing at a retrieved passage; table text is flagged and shrink values come from `config/`, not from RAG (ADR-010). Phase C3 delivered the daily market brief (`GET /brief/daily`, bearer-token protected): a deterministic price snapshot, an LLM-written comment checked by a guardrail that rejects any number not in the data (one retry, then a template fallback), stored once per day, delivered by an n8n workflow via Telegram. Phase C2 delivered the data model, idempotent loaders and data-quality checks.
