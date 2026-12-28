"""Turn a benchmark case into a runnable Django project.

A case directory holds:
  base.py        becomes shop/migrations/0001_initial.py, already on the base branch
  migration.py   becomes shop/migrations/0002_change.py, the migration under review
  models.py      optional, becomes shop/models.py
  expected.yaml  the ground truth
"""

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

BENCH = Path(__file__).parent
DEMO = BENCH.parent / "demo"


@dataclass(frozen=True, slots=True)
class Case:
    id: str
    path: Path
    holdout: bool
    expected: dict[str, Any]


def load_cases() -> list[Case]:
    return [
        Case(p.name, p, folder == "holdout", yaml.safe_load((p / "expected.yaml").read_text()))
        for folder in ("cases", "holdout")
        for p in sorted((BENCH / folder).iterdir())
        if p.is_dir()
    ]


def write_base(case: Case, target: Path) -> None:
    shutil.copy(DEMO / "manage.py", target)
    shutil.copy(DEMO / "pyproject.toml", target)
    shutil.copytree(DEMO / "config", target / "config", ignore=lambda *_: {"__pycache__"})
    migrations = target / "shop" / "migrations"
    migrations.mkdir(parents=True)
    (target / "shop" / "__init__.py").touch()
    (migrations / "__init__.py").touch()
    shutil.copy(case.path / "base.py", migrations / "0001_initial.py")
    if (case.path / "models.py").exists():
        shutil.copy(case.path / "models.py", target / "shop" / "models.py")


def write_change(case: Case, target: Path) -> None:
    shutil.copy(case.path / "migration.py", target / "shop" / "migrations" / "0002_change.py")
