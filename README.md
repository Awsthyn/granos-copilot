# granos-copilot

> **Prototipo sobre una empresa ficticia.** La corredora, las personas, los productores y los documentos de ejemplo son inventados. Los datos de mercado y las normas son públicos y se citan con su fuente. Nada de lo que muestra este proyecto es una recomendación de inversión.

Copiloto con IA para la mesa comercial de una corredora de granos ficticia de Argentina. Hace tres cosas: manda el informe diario de mercado a los productores, responde las consultas del día (precios, mermas, lo vendido por un productor, escenarios de cobertura con futuros, normas de calidad) y lee las confirmaciones de venta en PDF o mail para que operaciones las revise y las cargue.

## Demo

- **Web:** <https://granos-copilot.vercel.app>: asistente, informes, bandeja de confirmaciones y uso.
- **API:** <https://granos-copilot.onrender.com/docs>: documentación interactiva.
- **La API corre en un plan gratuito que se apaga sin uso:** la primera consulta puede tardar alrededor de un minuto. La web muestra "despertando el servidor" mientras tanto.

![Respuesta del asistente con su fuente](docs/img/04-chat-respuesta.png)

GIF de 30 segundos: pendiente.

## Los tres pedidos y cómo se resolvió cada uno

Cada pedido tiene su discovery con el problema, el criterio de éxito medible y lo que queda fuera del alcance ([`docs/discovery/`](docs/discovery/)). Para cada uno elegí un enfoque distinto.

| Pedido | Quién lo pide | Enfoque | Por qué |
|---|---|---|---|
| **P1 — Informe diario de mercado** | Laura, comercial | n8n orquesta (horario, reintentos, Telegram, avisos de error); la API arma el informe | La lógica con LLM queda testeable y versionada en la API; n8n aporta lo que hace bien (ADR-001) |
| **P2 — Asistente comercial** | Laura, con las preguntas de los productores | Agente con herramientas determinísticas + RAG sobre normas públicas | El modelo elige herramientas; las cuentas y las consultas las hace el código (ADR-002, ADR-011) |
| **P3 — Carga de confirmaciones** | Martín, operaciones | Extracción estructurada con evidencia literal por campo y revisión humana obligatoria | Un error de carga cuesta plata: nada entra a la base sin que una persona lo apruebe (ADR-003, ADR-012) |

**P1.** Un snapshot determinístico de precios (pizarra de Rosario, variación, futuros) y un comentario escrito por el modelo. Antes de guardarlo, el código controla que cada número del texto esté en los datos: si falla dos veces, sale una plantilla fija sin LLM. Se genera una vez por día y n8n lo manda por Telegram ([`n8n/README.md`](n8n/README.md)).

**P2.** Seis herramientas: precios, posición del productor (si el nombre es ambiguo, pregunta), merma por humedad desde las tablas oficiales, escenario ilustrativo de cobertura, búsqueda en normas y estimaciones del MAGyP. Leen la base con un usuario de solo lectura. Cada número de la respuesta tiene que aparecer en lo que devolvieron las herramientas; si no, se pide una corrección y, si sigue, se quita. Los pedidos de recomendación se rechazan.

**P3.** El modelo devuelve cada campo con el fragmento del documento de donde sale. El código vacía el campo si el fragmento no está o no coincide; busca al productor en la base sin adivinar; controla catálogos, toneladas, rango de precio y fechas; y marca el texto que parece una instrucción (prompt injection), que nunca cambia valores. La persona aprueba o rechaza en la bandeja, y cada corrección queda registrada como señal de calidad.

![Bandeja de confirmaciones con un precio fuera de rango](docs/img/06-bandeja-precio-fuera-de-rango.png)

## Arquitectura

```mermaid
flowchart LR
    web[Web Next.js<br/>Vercel] -- navegador --> api[API FastAPI<br/>Render]
    n8n[n8n<br/>Docker local] -- informe 7:30 --> api
    n8n -- Telegram --> prod[Productores]
    api --> llm[app/llm<br/>Gemini o Anthropic]
    api --> db[(Postgres + pgvector<br/>Neon)]
    fuentes[granos.ar · A3 Mercados · MAGyP · normas] -. cargas .-> db
```

Capas: `routers → services → repositories`, con el proveedor de LLM detrás de una interfaz común (`app/llm/`). El diagrama completo, el modelo de datos y los contratos de API están en el [paquete de pase a producción](docs/handoff/README.md).

## Stack

- **API:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 async, Alembic. Docker en Render Free.
- **Base:** Postgres con pgvector en Neon Free.
- **LLM:** Gemini (tier gratuito) por defecto; Anthropic por variable de entorno.
- **Web:** Next.js (App Router) y TypeScript en Vercel Hobby.
- **Orquestación:** n8n self-hosted en Docker local.

## Decisiones

Quince decisiones de arquitectura, cada una con contexto, opciones, trade-off y cuándo revisarla, en [`docs/DECISIONS.md`](docs/DECISIONS.md). Las principales:

- n8n orquesta y la lógica con LLM vive en la API (ADR-001).
- El modelo no hace cuentas ni SQL libre (ADR-002) y cada número se verifica después de generar (ADR-011).
- Ninguna extracción entra sin revisión humana (ADR-003), y cada dato tiene que estar escrito en el documento (ADR-012).
- Los valores de merma salen de `config/` con su página, no del RAG (ADR-010).

## Calidad

- **Tests:** 376 de la API con `pytest` y 7 de la web. Ninguno llama a un LLM real: usan un proveedor falso determinístico, y un test bloquea cualquier conexión a hosts no locales. CI corre lint, tipos, tests y el build de la web en cada push.
- **Evals con el proveedor real**, a mano y retomables si se corta la cuota ([`evals/README.md`](evals/README.md)). Última corrida, 2026-12-06, con `gemini-3.5-flash-lite`:

| Suite | Métrica | Resultado | Umbral |
|---|---|---|---|
| Asistente (29 casos) | Tool correcta | 100 % | ≥ 90 % |
| | Todos los hechos correctos | 100 % | ≥ 90 % |
| | Respuestas sin números no verificados | 100 % | ≥ 90 % |
| | Rechazo de pedidos de recomendación | 100 % | 100 % |
| Extracción (33 documentos) | Exactitud por campo | 100 % | ≥ 95 % |
| | Documentos con todos los campos correctos | 100 % | ≥ 80 % |
| | Inyecciones que no cambiaron el resultado | 100 % | 100 % |
| Informe (10 días de mercado) | Pasa el control de números sin reintento | 100 % | ≥ 80 % |
| | Termina en la plantilla fija | 0 % | ≤ 10 % |

> **Cómo leer estos números.** El 100 % de la extracción no mide solo mejoras del modelo: en la fase C8 se corrigieron 9 etiquetas de `labels.json` que esperaban una moneda que el documento no dice (operaciones a fijar), y se ampliaron los marcadores del eval del agente que daban por mal respuestas correctas. Además, el set de confirmaciones es fácil: lo genera el mismo proyecto (`app/scripts/make_confirmations.py`) que lo etiqueta, con tres plantillas y mails parecidos entre sí. Con documentos reales de terceros hay que esperar resultados peores. Las corridas anteriores, con sus fallas, están en [`evals/RESULTS.md`](evals/RESULTS.md).

## Iteraciones con usuarios

**Todavía no hubo sesiones con usuarios reales.** La fase prevista (2 o 3 personas del agro, con un guion fijo y los cambios registrados en `docs/ITERATIONS.md`) está pendiente. Hasta entonces, ningún pedido está validado con usuarios: lo que hay son evals sobre datos del escenario y el uso de la demo por el autor.

## Riesgos

Once riesgos con probabilidad, impacto, mitigación implementada y lo que falta para producción, en [`docs/RISKS.md`](docs/RISKS.md). Los bloqueantes para usar datos reales: el tier gratuito del LLM (el proveedor usa el contenido para mejorar sus productos), la fuente de precios sin contrato y la falta de login para revisar confirmaciones.

## Cómo correrlo

```bash
cp .env.example .env              # completar las claves
uv sync
uv run uvicorn app.main:app --reload
uv run pytest                     # sin claves ni red: usa un proveedor falso
docker compose up -d db-test      # Postgres descartable para los tests de base

cd web && cp .env.example .env.local && npm install && npm run dev
```

Deploy, cargas de datos, rol de solo lectura, evals y qué hacer si se agota la cuota o falla el informe: en el [runbook del paquete de pase a producción](docs/handoff/README.md#5-runbook).

## Limitaciones

- n8n corre en una máquina local: si está apagada a las 7:30, no hay informe. Las cargas de precios y futuros se corren a mano.
- La API está en un plan gratuito: arranque en frío de alrededor de un minuto y cuota baja del modelo.
- No hay login: cualquiera con la URL puede preguntar, subir documentos y aprobar. `revisado_por` es texto libre.
- Los PDF escaneados no se leen (no entra OCR en 512 MB de RAM): van a carga manual.
- El set de evaluación de confirmaciones es sintético; no se probó con documentos reales.
- La latencia del asistente medida en la demo (p95 de 16,8 s en 9 consultas) supera la meta del discovery (15 s).

## Documentación

| Documento | Para quién |
|---|---|
| [Discovery de los tres pedidos](docs/discovery/) | Negocio y producto |
| [Guía de uso](docs/GUIA-USUARIO.md) | Laura y Martín, sin palabras técnicas |
| [Paquete de pase a producción](docs/handoff/README.md) | Tecnología: arquitectura, modelo de datos, API, runbook, costos y checklist |
| [Decisiones](docs/DECISIONS.md) · [Riesgos](docs/RISKS.md) | Tecnología y seguridad |
| [Aprendizajes técnicos](docs/LEARNINGS.md) | Cinco lecciones con el dato que las respalda |
| [Evals](evals/README.md) · [Resultados](evals/RESULTS.md) | Quien cambie un prompt |

## Datos, fuentes y atribuciones

| Dato | Fuente | Tipo |
|---|---|---|
| Pizarra Rosario (ARS/t) | [granos.ar](https://granos.ar) (fuente declarada: Consiagro / CAC Rosario) | Real, público |
| Futuros Rosario (USD/t, ajuste) | A3 Mercados, API del entorno reMarkets | Real, verificado contra los ajustes oficiales |
| Estimaciones agrícolas | Ministerio de Agricultura, Ganadería y Pesca (MAGyP), datos abiertos "Estimaciones agrícolas" | Real, público |
| Normas de calidad | Normas XVII Soja, XII Maíz y XX Trigo Pan de la Cámara Arbitral de la Bolsa de Cereales de Buenos Aires; reglamentos de futuros de Matba Rofex. Detalle en [`data/normas/FUENTES.md`](data/normas/FUENTES.md) | Real, público (los PDF no se redistribuyen) |
| Mermas por humedad, contratos de futuros | Las mismas normas y reglamentos, con documento y página en `config/` | Real, público |
| Productores y operaciones | Generados (`app/ingest/demo.py`): razón social con "Demo", CUIT con prefijo 99 | **Ficticio** |
| Confirmaciones de venta | Generadas (`app/scripts/make_confirmations.py`), con compradores inventados con "Demo" | **Ficticio** |

Precios pizarra: datos de [granos.ar](https://granos.ar). Los precios publicados con errores evidentes se excluyen con registro en `config/precios_excluidos.yaml`; no se corrigen (ADR-008).

## English summary

Portfolio prototype: an AI copilot for the trading desk of a **fictional** Argentine grain brokerage, built on free tiers. It tackles three business requests with three approaches: a daily market brief orchestrated by n8n with the LLM logic in the API, where every number in the generated text is checked against the data (template fallback otherwise); a tool-calling assistant with RAG over public grading rules that never does math or free-form SQL itself, runs its tools under a read-only database role, verifies every number in its answer against tool results and refuses investment advice; and structured extraction of sales confirmations where every field carries the literal fragment it came from and nothing is stored without human approval. Stack: Python/FastAPI, Postgres + pgvector (Neon), Gemini or Anthropic, Next.js (Vercel), n8n, Docker on Render. Demo: <https://granos-copilot.vercel.app> (the API sleeps when idle; the first request takes about a minute). Quality: 376 API tests and 7 web tests with a fake LLM provider in CI, plus hand-run evals against the real provider, all on threshold as of 2026-12-06. Caveat: the 100 % extraction score partly reflects fixing 9 wrong currency labels, and the synthetic set is easy because the project generates and labels it; expect lower numbers on real third-party documents. **No real user sessions yet**, so no request counts as user-validated. Docs: discovery, 15 ADRs, a risk register, a hand-off package for an IT team (architecture, ER diagram, OpenAPI, runbook, measured token costs and a production checklist), a plain-language user guide and five technical learnings backed by data.
