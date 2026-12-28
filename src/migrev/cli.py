"""Find Django migrations that would lock or break a production Postgres."""

import argparse
import logging
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError

from migrev.advise.client import (
    AnthropicClient,
    LLMClient,
    LLMError,
    ReplayClient,
    SubscriptionClient,
)
from migrev.advise.run import advise
from migrev.advise.schema import CheckedAdvice
from migrev.bundle import load_bundle
from migrev.collect.run import collect
from migrev.config import Config, load_config
from migrev.errors import MigrevError
from migrev.model import Bundle, Finding, Severity
from migrev.report import Review, github, json, markdown
from migrev.rules.engine import analyze

EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_ERROR = 2

_FORMATS = {"markdown": markdown.render, "json": json.render, "github": github.render}

logger = logging.getLogger("migrev")


def _parser() -> argparse.ArgumentParser:
    project = argparse.ArgumentParser(add_help=False)
    project.add_argument("--base", required=True, help="commit or branch to compare with")
    project.add_argument("--project-dir", type=Path, default=Path(), help="where manage.py is")
    project.add_argument("--settings", help="Django settings module")
    project.add_argument(
        "--python", default=sys.executable, help="interpreter that can import the project"
    )
    report = argparse.ArgumentParser(add_help=False)
    report.add_argument("--format", choices=_FORMATS, default="markdown")
    report.add_argument("--fail-on", choices=["block", "warn"], help="default: block")
    report.add_argument(
        "--llm",
        choices=["off", "api", "subscription", "replay"],
        default="off",
        help="who explains the findings: the Claude API (billed per token), your own signed-in "
        "`claude` program (uses your plan's limits), or recorded answers. Sends the migration's "
        "code and SQL to Anthropic, except with 'off' and 'replay'",
    )
    report.add_argument("--model", help="default: claude-sonnet-5-6")
    report.add_argument(
        "--cassettes", type=Path, help="recorded answers; missing ones are added unless replaying"
    )

    parser = argparse.ArgumentParser(prog="migrev", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "check", parents=[project, report], help="collect and review in one step, locally"
    )
    collect_parser = commands.add_parser(
        "collect", parents=[project], help="write a bundle; runs the project's code"
    )
    collect_parser.add_argument("--out", type=Path, default=Path("bundle.json"))
    review_parser = commands.add_parser(
        "review",
        parents=[report],
        help="judge a bundle; runs no project code and reads no pyproject.toml",
    )
    review_parser.add_argument("--bundle", type=Path, required=True)
    review_parser.add_argument("--postgres-version", type=int)
    review_parser.add_argument("--disable", action="append", metavar="RULE")
    review_parser.add_argument("--large-table", action="append", metavar="TABLE")
    return parser


def _collect(args: argparse.Namespace, config: Config) -> Bundle:
    settings = args.settings or config.settings_module or os.environ.get("DJANGO_SETTINGS_MODULE")
    bundle = collect(args.project_dir, args.base, settings, args.python)
    for migration in bundle.migrations:
        if migration.collect_error:
            logger.error("cannot collect %s: %s", migration.path, migration.collect_error)
    return bundle


def _max_cost() -> float:
    text = os.environ.get("MAX_COST_USD") or "5"
    try:
        value = float(text)
    except ValueError:
        value = -1
    if not 0 <= value < float("inf"):
        raise MigrevError(f"MAX_COST_USD must be a number of dollars, not {text!r}")
    return value


def _client(args: argparse.Namespace) -> LLMClient:
    if args.llm == "replay":
        return ReplayClient(args.cassettes)
    client = AnthropicClient() if args.llm == "api" else SubscriptionClient()
    return ReplayClient(args.cassettes, client) if args.cassettes else client


def _advise(
    bundle: Bundle, findings: list[Finding], config: Config, args: argparse.Namespace
) -> dict[str, CheckedAdvice]:
    if args.llm == "off" or all(f.suppressed is not None for f in findings):
        return {}
    max_cost = _max_cost()
    try:
        client = _client(args)
    except LLMError as exc:
        # Explanations are optional; the verdict of the rules must still be reported.
        logger.warning("no explanations: %s", exc)
        return {}
    return advise(
        bundle,
        findings,
        client,
        model=config.model,
        postgres_version=config.postgres_version,
        max_cost_usd=max_cost,
    )


def _review(bundle: Bundle, config: Config, args: argparse.Namespace) -> int:
    findings = analyze(bundle, config.disable, config.postgres_version, config.large_tables)
    review = Review(bundle, findings, _advise(bundle, findings, config, args))
    sys.stdout.write(_FORMATS[args.format](review).rstrip("\n") + "\n")
    if review.errors:
        return EXIT_ERROR
    failing = review.count(Severity.BLOCK)
    if config.fail_on is Severity.WARN:
        failing += review.count(Severity.WARN)
    return EXIT_FINDINGS if failing else EXIT_OK


def _review_config(args: argparse.Namespace) -> Config:
    options = {
        "fail_on": args.fail_on,
        "postgres_version": args.postgres_version,
        "disable": args.disable,
        "large_tables": args.large_table,
        "model": args.model,
    }
    return _validated({k: v for k, v in options.items() if v is not None})


def _validated(options: dict[str, object]) -> Config:
    try:
        return Config.model_validate(options)
    except ValidationError as exc:
        raise MigrevError(f"invalid options: {exc}") from exc


def _run(args: argparse.Namespace) -> int:
    if args.command == "review":
        return _review(load_bundle(args.bundle), _review_config(args), args)
    config = load_config(args.project_dir)
    bundle = _collect(args, config)
    if args.command == "collect":
        args.out.write_text(bundle.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return EXIT_ERROR if any(m.collect_error for m in bundle.migrations) else EXIT_OK
    overrides = {k: v for k in ("fail_on", "model") if (v := getattr(args, k))}
    return _review(bundle, _validated({**config.model_dump(), **overrides}), args)


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="level=%(levelname)s logger=%(name)s %(message)s",
    )
    # The SDK logs every request; migrev logs its own calls.
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    parser = _parser()
    args = parser.parse_args(argv)
    if getattr(args, "llm", None) == "replay" and not args.cassettes:
        parser.error("--llm replay needs --cassettes")
    try:
        return _run(args)
    except MigrevError as exc:
        logger.error("%s", exc)
    except Exception:
        # Python would exit with 1, which means "findings" here.
        logger.exception("internal error")
    return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
