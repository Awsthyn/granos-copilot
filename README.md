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

**Estado:** fase C2, modelo de datos y carga. La base (Postgres + pgvector) tiene granos, precios, productores, operaciones, estimaciones agrícolas y telemetría de LLM, más tres vistas documentadas. Hay comandos de carga idempotentes y chequeos de calidad. Todavía no hay funcionalidades de negocio con LLM.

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

## Datos y cargas

Todas las cargas son idempotentes (upsert): correrlas dos veces deja la base igual.

```bash
uv run python -m app.ingest pizarra              # baja la pizarra de granos.ar a data/precios.csv
uv run python -m app.ingest precios data/precios.csv
uv run python -m app.ingest futuros-a3           # ajustes de futuros A3 del día (correr después del cierre)
uv run python -m app.ingest estimaciones         # CSV del MAGyP en data/raw/ (soja, maíz, trigo, girasol)
uv run python -m app.ingest demo                 # 40 productores y 400 operaciones FICTICIOS, semilla fija
uv run python -m app.ingest check                # chequeos de calidad; sale con código 1 si alguno falla
```

| Dato | Fuente | Tipo |
|------|--------|------|
| Pizarra Rosario (ARS/t) | [granos.ar](https://granos.ar) (fuente declarada: Consiagro / CAC Rosario) | Real, público |
| Futuros Rosario (USD/t, ajuste) | A3 Mercados, API del entorno reMarkets | Real, verificado contra los ajustes oficiales |
| Estimaciones agrícolas | MAGyP, datos abiertos "Estimaciones agrícolas" | Real, público |
| Productores y operaciones | Generados (`app/ingest/demo.py`): razón social con "Demo", CUIT con prefijo 99 | **Ficticio** |
| Mermas por humedad, contratos de futuros | Normas CABC y reglamentos Matba Rofex, con página (`config/`) | Real, público |

Precios pizarra: datos de [granos.ar](https://granos.ar). Los precios publicados con errores evidentes se excluyen con registro en `config/precios_excluidos.yaml`; no se corrigen. Las decisiones de fuentes y calidad están en los ADR-004 a ADR-008.

## English summary

Portfolio prototype (Forward Deployed Engineer style): an AI copilot for the trading desk of a **fictional** Argentine grain brokerage. It tackles three business requests with three approaches: an n8n-orchestrated daily market report (LLM logic in the API), a tool-calling + RAG assistant that never does math or free-form SQL itself, and structured extraction of sales confirmations with mandatory human review. Stack: Python/FastAPI, Postgres + pgvector (Neon), Gemini or Anthropic, Next.js, n8n — all on free tiers. Status: phase C2 — data model (Postgres + pgvector, three documented SQL views), idempotent loaders for public prices (granos.ar pizarra, A3 futures settlements), MAGyP crop estimates and fictitious demo producers/sales, plus data-quality checks; no LLM business features yet.
