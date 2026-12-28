"""Run the worker in the project's own interpreter."""

import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from migrev.errors import MigrevError

_WORKER = Path(__file__).with_name("_worker.py")
_TIMEOUT_SECONDS = 300
# libpq reads these, so they apply to whatever connection the project configures.
# Collecting SQL never writes; the read-only default makes Postgres enforce that.
_PG_OPTIONS = (
    "-c statement_timeout=30s -c lock_timeout=5s "
    "-c idle_in_transaction_session_timeout=60s -c default_transaction_read_only=on"
)


def _environment() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in {"ANTHROPIC_API_KEY", "GITHUB_TOKEN"}}
    env["PGAPPNAME"] = "migrev"
    env["PGOPTIONS"] = f"{env.get('PGOPTIONS', '')} {_PG_OPTIONS}".strip()
    env["PGCONNECT_TIMEOUT"] = env.get("PGCONNECT_TIMEOUT", "10")
    return env


def run_worker(
    python: str, project_dir: Path, settings_module: str | None, paths: list[Path]
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="migrev-") as tmp:
        request, response = Path(tmp, "request.json"), Path(tmp, "response.json")
        request.write_text(
            json.dumps(
                {
                    "project_dir": str(project_dir),
                    "settings_module": settings_module,
                    "paths": [str(p) for p in paths],
                }
            ),
            encoding="utf-8",
        )
        try:
            process = subprocess.run(  # noqa: S603
                [python, str(_WORKER), str(request), str(response)],
                cwd=project_dir,
                env=_environment(),
                capture_output=True,
                text=True,
                timeout=_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise MigrevError(f"cannot load the Django project: {exc}") from exc
        if not response.is_file():
            tail = process.stderr.strip()[-2000:]
            raise MigrevError(f"the collector exited with code {process.returncode}: {tail}")
        data: dict[str, Any] = json.loads(response.read_text(encoding="utf-8"))
    if "error" in data:
        raise MigrevError(f"cannot load the Django project: {data['error']}")
    return data
