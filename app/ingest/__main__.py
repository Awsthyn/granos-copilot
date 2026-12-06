"""CLI: `uv run python -m app.ingest <command>`.

Commands (all idempotent):
    estimaciones [--csv PATH]   MAGyP crop estimates (soja, maíz, trigo, girasol)
    precios [PATH]              price CSV (default data/precios.csv)
    pizarra [--dias N] [--csv]  download granos.ar pizarra history into the price CSV
    futuros-a3                  today's A3 futures settlement prices (run after the close)
    demo [--seed N]             fictitious producers and sales
    check                       data-quality checks; exit code 1 if any fails
    normas [DIR]                regulation PDFs -> chunks + embeddings (default data/normas/);
                                resumable: exit code 3 if the embedding quota ran out

Uses DATABASE_URL (pooled) from the environment / .env; `normas` also needs GEMINI_API_KEY.
"""

import argparse
import asyncio
import io
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.domain_config import DomainConfigError, load_rangos
from app.db.session import create_engine, session_factory
from app.ingest import commands
from app.ingest.a3 import A3Error
from app.ingest.demo import DEFAULT_SEED
from app.ingest.estimaciones import DEFAULT_CSV
from app.ingest.normas import FuentesError
from app.ingest.precios import PriceFileError
from app.llm.errors import LLMConfigError
from app.llm.factory import build_embedder
from app.repositories.llm_calls import DbCallLogger

DEFAULT_PRECIOS_CSV = Path("data/precios.csv")
DEFAULT_NORMAS_DIR = Path("data/normas")
EXIT_QUOTA = 3

Sessions = async_sessionmaker[AsyncSession]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.ingest", description="Idempotent data loads and quality checks."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    estimaciones = sub.add_parser("estimaciones", help="MAGyP crop estimates")
    estimaciones.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    precios = sub.add_parser("precios", help="load a price CSV")
    precios.add_argument("path", type=Path, nargs="?", default=DEFAULT_PRECIOS_CSV)
    pizarra = sub.add_parser("pizarra", help="download granos.ar pizarra into the price CSV")
    pizarra.add_argument("--dias", type=int, default=365, choices=range(1, 366), metavar="1-365")
    pizarra.add_argument("--csv", type=Path, default=DEFAULT_PRECIOS_CSV)
    sub.add_parser("futuros-a3", help="capture A3 futures settlement prices")
    demo = sub.add_parser("demo", help="fictitious producers and sales")
    demo.add_argument("--seed", type=int, default=DEFAULT_SEED)
    sub.add_parser("check", help="data-quality checks")
    normas = sub.add_parser("normas", help="regulation PDFs -> chunks + embeddings (RAG)")
    normas.add_argument("directory", type=Path, nargs="?", default=DEFAULT_NORMAS_DIR)
    return parser


def _database_url(settings: Settings) -> str:
    secret = settings.database_url or settings.database_url_direct
    if secret is None or not secret.get_secret_value():
        raise SystemExit("Set DATABASE_URL (see .env.example)")
    return secret.get_secret_value()


async def _with_db(settings: Settings, action: Callable[[Sessions], Awaitable[int]]) -> int:
    engine = create_engine(_database_url(settings))
    try:
        return await action(session_factory(engine))
    finally:
        await engine.dispose()


async def _run(args: argparse.Namespace, settings: Settings) -> int:
    if args.command == "pizarra":
        print(await commands.download_pizarra(args.csv, args.dias))
        return 0

    async def action(sessions: Sessions) -> int:
        match args.command:
            case "estimaciones":
                print(await commands.load_estimaciones(sessions, args.csv))
            case "precios":
                print(await commands.load_precios(sessions, args.path))
            case "demo":
                print(await commands.load_demo(sessions, args.seed))
            case "futuros-a3":
                print(commands.format_futures(await commands.capture_futures(sessions, settings)))
            case "normas":
                embedder = build_embedder(settings, DbCallLogger(sessions, feature="rag"))
                load = await commands.load_normas(sessions, embedder, args.directory)
                print(commands.format_normas(load))
                return EXIT_QUOTA if load.cuota_agotada else 0
            case "check":
                results = await commands.run_quality_checks(sessions, load_rangos())
                print(commands.format_checks(results))
                return 0 if all(r.ok for r in results) else 1
            case _:
                raise AssertionError(f"unknown command {args.command}")
        return 0

    return await _with_db(settings, action)


def main(argv: list[str] | None = None) -> int:
    stdout: object = sys.stdout
    if isinstance(stdout, io.TextIOWrapper):
        stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    args = _parser().parse_args(argv)
    try:
        return asyncio.run(_run(args, get_settings()))
    except (
        DomainConfigError,
        PriceFileError,
        A3Error,
        FuentesError,
        LLMConfigError,
        FileNotFoundError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
