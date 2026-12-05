# CLAUDE.md — granos-copilot

AI copilot prototype for the trading desk of a **fictional** Argentine grain brokerage. Portfolio project. Three business requests, three approaches:

- **P1** — daily market report for producers: orchestration in n8n, LLM logic in the API. See `docs/discovery/p1-informe-diario.md`.
- **P2** — commercial assistant (prices, quality discounts, sold position, futures hedging scenarios): tool-calling agent + RAG over public regulations. See `docs/discovery/p2-asistente-comercial.md`.
- **P3** — sales confirmation intake from PDF/mail: structured extraction + validations + human review. See `docs/discovery/p3-carga-confirmaciones.md`.

Architecture decisions live in `docs/DECISIONS.md`. Read the relevant ADR before changing something it covers; add a new ADR instead of silently contradicting one.

## Language

- Code, comments, identifiers, commit messages, PR descriptions: **English**.
- UI text and documents for business users (`docs/discovery/`, user-facing copy): **Rioplatense Spanish** (voseo).
- README: Spanish, with a short English summary.

## Stack

- **API:** Python 3.12+, managed with `uv`. FastAPI, Pydantic v2, SQLAlchemy 2.0 async + asyncpg, Alembic, pgvector.
- **DB:** Postgres on Neon (free tier) with pgvector.
- **LLM:** Gemini (free tier) by default; Anthropic selectable via env var.
- **Web:** Next.js (App Router) + TypeScript in `/web`, deployed on Vercel Hobby.
- **API hosting:** Render Free.
- **Orchestration:** n8n self-hosted in local Docker.

## Layers

```
routers  ->  services  ->  repositories
                 |
               app/llm/   (provider interface)
```

- **Routers:** HTTP only (parsing, status codes, auth dependencies). No business logic, no DB access.
- **Services:** business logic. Depend on repositories and on the `app/llm` interface, never on concrete SDKs.
- **Repositories:** all DB access. Per-user filtering (who can see which position) is enforced here, not in prompts.
- **`app/llm/`:** one common provider interface (chat, tool calling, structured output, embeddings) with Gemini and Anthropic implementations and a fake deterministic provider for tests. **No module outside `app/llm/` may import the Gemini or Anthropic SDKs.**
- Provider selection by env var only.

## Domain rules

- **The brokerage is fictional.** Never use names, brands, logos or data of real companies (brokerages, buyers, producers) as actors in the scenario. Public institutions may be cited only as data sources.
- **Data is public or fictional, nothing else.** Fictional data is labeled as such. Never commit real confirmations, contracts or personal data.
- **Domain values are never invented.** Quality discount tables (mermas), futures contract specifications and similar values are loaded from files in `config/`, each entry with source document, version/date and page. If a value has no source, it does not go in `config/`; ask instead.
- Numbers in discovery docs without a source are marked "supuesto del escenario". Keep that convention.

## Assistant principles (P2, and any LLM-generated text in P1)

- Answer only with data from tools or retrieved passages.
- Cite the source of every number and every rule (tool + data date, or document + page).
- Label illustrative/fictional data explicitly.
- **No buy/sell/hedge recommendations.** Futures trading is regulated by the CNV. The assistant informs and computes scenarios; it never says what the user should do.
- If it does not have the data, it says so. No guessing.
- The LLM never does arithmetic or free-form SQL (ADR-002). Calculations happen in deterministic tools with validated parameters.
- In P3, no extraction is persisted without human approval; corrections are stored as a quality signal (ADR-003).

## Tests and evals

- **No unit test calls a real LLM API.** Use the fake deterministic provider from `app/llm/`.
- Real LLM calls only in evals, marked (e.g. `@pytest.mark.eval`), excluded from the default run, and executed by hand.
- `tests/conftest.py` blocks DNS resolution of non-local hosts in every non-eval test; do not weaken it.
- Manual check of the real provider (spends quota, never in CI): `uv run python -m app.scripts.llm_smoke`.
- Unit tests must not depend on network access or on Neon; use a local/test Postgres or fixtures.
- Parsers of external sources are tested against saved fixtures.

## Free-tier constraints

Design for these; do not "fix" them by assuming a paid plan.

- **Gemini free tier:** low requests-per-minute and daily quotas (check current limits, they change). Minimize calls, cache where safe, retry with backoff, handle 429 gracefully.
- **Neon free:** ~1 GB storage. Keep embeddings and stored documents small; don't store raw PDFs long-term.
- **Render Free:** 512 MB RAM — no local embedding models, no heavy OCR, keep dependencies lean. **Ephemeral disk** — never rely on local files surviving a restart or deploy. **Sleeps on inactivity** — callers (n8n, web) must tolerate cold starts (warm-up + retries). **No pre-deploy command** — migrations are not run by Render; run Alembic explicitly (documented command), never implicitly on every boot without a lock.
- **Vercel Hobby:** keep server-side work in the API, not in long-running Next.js functions.
- **n8n:** runs locally; if the machine is off, P1 does not run. Documented limitation.

## Configuration and secrets

- Config **only via environment variables** (Pydantic settings). No hardcoded URLs, keys or model names outside settings.
- `.env.example` lists every variable with fake values. Keep it in sync when adding a variable.
- **Never commit secrets.** `.env`, keys and credentials stay out of git. If a secret is committed by mistake, stop and tell the user (it must be rotated, not just deleted).

## Definition of done

Before calling anything done, run and report the **actual commands and their actual output** (not "should pass"):

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
```

If `/web` was touched, also:

```bash
cd web && npm run lint && npm run typecheck && npm run build
```

All green, or explicitly state what failed and why.
