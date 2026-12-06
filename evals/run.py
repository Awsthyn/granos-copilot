"""Run the evals with the real provider and write evals/RESULTS.md.

    uv run python -m evals.run all              # agent, extraction, brief
    uv run python -m evals.run agent --pause 8  # one suite, slower pacing
    uv run python -m evals.run agent --check    # resolve expected facts only (no LLM)
    uv run python -m evals.run agent --fresh    # forget cached outputs for this prompt/model

Resumable: every case's LLM output is cached in evals/.cache (per provider, model and
PROMPT_VERSION). If the quota runs out, run the same command again later: cached cases are not
re-sent. Exit codes: 0 every threshold met, 1 some threshold failed, 3 stopped by quota.
"""

import argparse
import asyncio
import io
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncEngine

from app.agent.tools.base import ToolContext
from app.core.config import Settings, get_settings
from app.core.domain_config import get_domain_config
from app.db.session import create_engine, session_factory
from app.llm.factory import build_llm_provider
from app.llm.telemetry import InMemoryCallLogger
from evals import agent_eval, brief_eval, extraction_eval
from evals.common import (
    EVALS_DIR,
    Check,
    QuotaStopError,
    SuiteReport,
    check_thresholds,
    load_thresholds,
)

BUSINESS_TZ = ZoneInfo("America/Argentina/Buenos_Aires")
RESULTS_FILE = EVALS_DIR / "RESULTS.md"
RUNS_MARKER = "<!-- runs: newest first -->"
SUITES = ("agent", "extraction", "brief")
DEFAULT_PAUSE_SECONDS = 5.0

HEADER = f"""# Resultados de evals

Generado por `uv run python -m evals.run`. Cada corrida usa el proveedor real y gasta cuota:
no corre en CI ni en `pytest`. Los umbrales están en `evals/thresholds.yaml`; las métricas
"informativas" no tienen umbral. Casos: `evals/agent_cases.yaml`,
`data/confirmaciones/labels.json` y 10 días de mercado guardados.

{RUNS_MARKER}
"""


def _pct(value: float | None) -> str:
    return "sin datos" if value is None else f"{value:.0%}"


def render_run(started: datetime, reports: list[SuiteReport], checks: list[Check]) -> str:
    by_metric = {(c.suite, c.metric): c for c in checks}
    lines = [f"## {started:%Y-%m-%d %H:%M} (hora de Buenos Aires)", ""]
    lines += [
        "| Suite | Proveedor | Modelo | PROMPT_VERSION | Casos | Llamadas LLM |",
        "|---|---|---|---|---|---|",
    ]
    for r in reports:
        lines.append(
            f"| {r.suite} | {r.provider} | {r.model} | `{r.prompt_version}` | {r.casos} "
            f"| {r.llm_calls} |"
        )
    lines += ["", "| Suite | Métrica | Valor | Umbral | Resultado |", "|---|---|---|---|---|"]
    for r in reports:
        for metric, value in r.metrics.items():
            check = by_metric.get((r.suite, metric))
            bound = check.bound if check else "informativo"
            status = ("✅ cumple" if check.passed else "❌ no cumple") if check else "—"
            label = r.labels.get(metric, metric)
            lines.append(f"| {r.suite} | {label} | {_pct(value)} | {bound} | {status} |")
    for r in reports:
        if r.notes or r.failures:
            lines += ["", f"**{r.suite}**", ""]
            lines += [f"- {note}" for note in r.notes]
            lines += [f"- ❌ {failure}" for failure in r.failures]
    return "\n".join(lines) + "\n"


def write_results(section: str) -> None:
    current = RESULTS_FILE.read_text(encoding="utf-8") if RESULTS_FILE.exists() else HEADER
    if RUNS_MARKER not in current:
        current = HEADER + current
    head, _, runs = current.partition(RUNS_MARKER)
    RESULTS_FILE.write_text(
        f"{head}{RUNS_MARKER}\n\n{section}\n{runs.lstrip()}".rstrip() + "\n", encoding="utf-8"
    )


async def _main(args: argparse.Namespace, settings: Settings) -> int:
    url = settings.database_url_readonly or settings.database_url
    if url is None or not url.get_secret_value():
        print("error: hace falta DATABASE_URL_READONLY (o DATABASE_URL)", file=sys.stderr)
        return 2
    engine: AsyncEngine = create_engine(url.get_secret_value())
    readonly = session_factory(engine)
    # The brief and the extraction read with the main role in production (only the agent's
    # tools use the read-only role and its 3 s timeout); mirror that.
    main_url = settings.database_url
    main_engine = (
        create_engine(main_url.get_secret_value())
        if main_url is not None and main_url.get_secret_value()
        else engine
    )
    main_sessions = session_factory(main_engine)
    domain = get_domain_config()
    started = datetime.now(BUSINESS_TZ)
    today = started.date()
    suites = SUITES if args.suite == "all" else (args.suite,)
    try:
        if args.check:
            # No embedder: the checked facts come from tools without embeddings and config.
            ctx = ToolContext(
                readonly_sessions=readonly,
                embedder=None,  # pyright: ignore[reportArgumentType]
                domain=domain,
                today=today,
            )
            problems = await agent_eval.check_cases(ctx)
            for problem in problems:
                print(f"  ❌ {problem}")
            return 1 if problems else 0

        calls = InMemoryCallLogger()
        llm = build_llm_provider(settings, calls)
        print(f"Proveedor {llm.name} / {llm.chat_model}; pausa {args.pause:.0f} s entre casos")
        reports: list[SuiteReport] = []
        for suite in suites:
            match suite:
                case "agent":
                    report = await agent_eval.run_suite(
                        llm=llm,
                        calls=calls,
                        readonly_sessions=readonly,
                        domain=domain,
                        today=today,
                        pause=args.pause,
                        fresh=args.fresh,
                    )
                case "extraction":
                    report = await extraction_eval.run_suite(
                        llm=llm,
                        calls=calls,
                        readonly_sessions=main_sessions,
                        rangos=domain.rangos,
                        today=today,
                        pause=args.pause,
                        fresh=args.fresh,
                    )
                case _:
                    report = await brief_eval.run_suite(
                        llm=llm,
                        calls=calls,
                        sessions=main_sessions,
                        pause=args.pause,
                        fresh=args.fresh,
                    )
            reports.append(report)
    except QuotaStopError as exc:
        print(
            f"\nCuota del proveedor agotada ({exc}). Lo ya corrido quedó en evals/.cache: "
            "volvé a correr el mismo comando más tarde para retomar.",
            file=sys.stderr,
        )
        return 3
    finally:
        await engine.dispose()
        if main_engine is not engine:
            await main_engine.dispose()

    thresholds = load_thresholds()
    checks = [c for r in reports for c in check_thresholds(r.suite, r.metrics, thresholds[r.suite])]
    section = render_run(started, reports, checks)
    write_results(section)
    print("\n" + section)
    failed = [c for c in checks if not c.passed]
    for c in failed:
        print(f"❌ {c.suite}.{c.metric} = {_pct(c.value)} (umbral {c.bound})")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    stdout: object = sys.stdout
    if isinstance(stdout, io.TextIOWrapper):
        stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    parser = argparse.ArgumentParser(prog="python -m evals.run", description=__doc__)
    parser.add_argument("suite", choices=(*SUITES, "all"))
    parser.add_argument(
        "--pause",
        type=float,
        default=DEFAULT_PAUSE_SECONDS,
        help="segundos entre casos (cuota del tier gratuito)",
    )
    parser.add_argument("--fresh", action="store_true", help="ignorar resultados en caché")
    parser.add_argument(
        "--check", action="store_true", help="solo resolver los hechos esperados, sin LLM"
    )
    args = parser.parse_args(argv)
    return asyncio.run(_main(args, get_settings()))


if __name__ == "__main__":
    sys.exit(main())
