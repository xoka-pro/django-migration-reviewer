"""Run the three tools on the migration ``shop.0002_change`` of a project.

Each function returns the ids of the rules that fired.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

POSTGRES_MAJOR = 17

_LINTER = """
import json, os, sys
sys.path.insert(0, os.getcwd())
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
import django
django.setup()
from django_migration_linter import MigrationLinter
found = []
class Recorder(MigrationLinter):
    def print_errors(self, errors):
        found.extend(issue.code for issue in errors)
    print_warnings = print_errors
Recorder(no_cache=True, no_output=True).lint_all_migrations("shop", "0002_change")
print(json.dumps(sorted(set(found))))
"""


class ToolError(Exception):
    pass


def run(
    args: list[str],
    cwd: Path,
    ok: tuple[int, ...] = (0,),
    stdin: str = "",
    env: dict[str, str] | None = None,
) -> str:
    done = subprocess.run(
        args, cwd=cwd, capture_output=True, text=True, input=stdin, env=env, check=False
    )
    if done.returncode not in ok:
        raise ToolError(f"{args[0]} exited with {done.returncode}: {done.stderr.strip()[-500:]}")
    return done.stdout


def linter(project: Path) -> list[str]:
    return json.loads(run([sys.executable, "-c", _LINTER], project))


def squawk(project: Path) -> list[str]:
    try:
        sql = run([sys.executable, "manage.py", "sqlmigrate", "shop", "0002"], project)
    except ToolError:
        return ["SQLMIGRATE_ERROR"]  # the same name as in django-migration-linter
    program = Path(sys.executable).with_name("squawk")
    version = f"--pg-version={POSTGRES_MAJOR}.0"
    # Exit code 1 means that a rule fired.
    out = run([str(program), "--reporter=json", version], project, ok=(0, 1), stdin=sql)
    return sorted({violation["rule_name"] for violation in json.loads(out)})


def migrev(project: Path, base: str, bundle: Path) -> list[str]:
    from migrev.model import Bundle, Severity
    from migrev.rules.engine import analyze

    program = [sys.executable, "-m", "migrev.cli"]
    run(
        [*program, "collect", "--base", base, "--project-dir", str(project), "--out", str(bundle)],
        project,
    )
    findings = analyze(Bundle.model_validate_json(bundle.read_text()))
    return sorted({f.rule_id for f in findings if f.severity is not Severity.INFO})


def commit(project: Path) -> str:
    git = ["git", "-c", "user.name=bench", "-c", "user.email=bench@example.com"]
    if not (project / ".git").exists():
        run([*git, "init", "-q", "-b", "main"], project)
    run([*git, "add", "-A"], project)
    run([*git, "-c", "commit.gpgsign=false", "commit", "-qm", "x"], project)
    return run([*git, "rev-parse", "HEAD"], project).strip()


def postgres_env(container) -> None:
    os.environ.update(
        PGHOST=container.get_container_host_ip(),
        PGPORT=str(container.get_exposed_port(5432)),
        PGUSER="migrev",
        PGPASSWORD="migrev",
        PGDATABASE=container.dbname,
    )
