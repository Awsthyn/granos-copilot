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

**Estado:** fase de discovery. Todavía no hay código de la aplicación.

## English summary

Portfolio prototype (Forward Deployed Engineer style): an AI copilot for the trading desk of a **fictional** Argentine grain brokerage. It tackles three business requests with three approaches: an n8n-orchestrated daily market report (LLM logic in the API), a tool-calling + RAG assistant that never does math or free-form SQL itself, and structured extraction of sales confirmations with mandatory human review. Stack: Python/FastAPI, Postgres + pgvector (Neon), Gemini or Anthropic, Next.js, n8n — all on free tiers. Status: discovery phase, no application code yet.
