"""Find Django migrations that would lock or break a production Postgres."""

import argparse
import logging
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError

from migrev.bundle import load_bundle
from migrev.collect.run import collect
from migrev.config import Config, load_config
from migrev.errors import MigrevError
from migrev.model import Bundle, Severity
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


def _review(bundle: Bundle, config: Config, output_format: str) -> int:
    findings = analyze(bundle, config.disable, config.postgres_version, config.large_tables)
    review = Review(bundle, findings)
    sys.stdout.write(_FORMATS[output_format](review).rstrip("\n") + "\n")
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
    }
    try:
        return Config.model_validate({k: v for k, v in options.items() if v is not None})
    except ValidationError as exc:
        raise MigrevError(f"invalid options: {exc}") from exc


def _run(args: argparse.Namespace) -> int:
    if args.command == "review":
        return _review(load_bundle(args.bundle), _review_config(args), args.format)
    config = load_config(args.project_dir)
    bundle = _collect(args, config)
    if args.command == "collect":
        args.out.write_text(bundle.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return EXIT_ERROR if any(m.collect_error for m in bundle.migrations) else EXIT_OK
    if args.fail_on:
        config = config.model_copy(update={"fail_on": Severity(args.fail_on)})
    return _review(bundle, config, args.format)


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="level=%(levelname)s logger=%(name)s %(message)s",
    )
    args = _parser().parse_args(argv)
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
