"""Command line entry point."""

import argparse
import logging
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from migrev.collect.run import collect
from migrev.config import load_config
from migrev.errors import MigrevError

EXIT_OK = 0
EXIT_ERROR = 2

logger = logging.getLogger("migrev")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="migrev", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    collect_parser = commands.add_parser("collect", help="write a bundle of changed migrations")
    collect_parser.add_argument("--base", required=True, help="commit or branch to compare with")
    collect_parser.add_argument("--out", type=Path, default=Path("bundle.json"))
    collect_parser.add_argument("--project-dir", type=Path, default=Path())
    collect_parser.add_argument("--settings", help="Django settings module")
    collect_parser.add_argument(
        "--python", default=sys.executable, help="interpreter that can import the project"
    )
    return parser


def _collect(args: argparse.Namespace) -> int:
    config = load_config(args.project_dir)
    settings = args.settings or config.settings_module or os.environ.get("DJANGO_SETTINGS_MODULE")
    bundle = collect(args.project_dir, args.base, settings, args.python)
    args.out.write_text(bundle.model_dump_json(indent=2) + "\n", encoding="utf-8")
    failed = [m for m in bundle.migrations if m.collect_error]
    for migration in failed:
        logger.error("cannot collect %s: %s", migration.path, migration.collect_error)
    return EXIT_ERROR if failed else EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="level=%(levelname)s logger=%(name)s %(message)s",
    )
    args = _parser().parse_args(argv)
    try:
        return _collect(args)
    except MigrevError as exc:
        logger.error("%s", exc)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
