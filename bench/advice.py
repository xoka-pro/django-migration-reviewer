"""Does the generated code run? Applies the suggested steps to a small, filled database."""

import ast
import os
import sys
import uuid
from pathlib import Path

import psycopg
from psycopg import sql

from bench.project import Case, write_base
from bench.tools import ToolError, run
from migrev.advise.schema import CheckedAdvice

ROWS = 5

# Loops in data migrations do nothing on empty tables, so every table gets a few rows.
_SEED = f"""
import datetime, os, sys, uuid
sys.path.insert(0, os.getcwd())
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
import django
django.setup()
from django.db import connection, models
from django.db.migrations.loader import MigrationLoader
now = datetime.datetime.now(datetime.UTC)
made = {{}}
def value(field, i):
    if field.is_relation:
        return fill(field.related_model)[i]
    for kind, result in (
        (models.CharField, f"v{{i}}"), (models.TextField, f"v{{i}}"),
        (models.BooleanField, True), (models.IntegerField, i + 1), (models.DecimalField, i + 1),
        (models.FloatField, i + 1), (models.DateTimeField, now), (models.DateField, now.date()),
        (models.UUIDField, uuid.uuid4()), (models.JSONField, {{}}),
    ):
        if isinstance(field, kind):
            return result
    raise TypeError(f"cannot fill a {{type(field).__name__}}")
def fill(model):
    if model._meta.label not in made:
        concrete = model._meta.local_concrete_fields
        fields = [f for f in concrete if not isinstance(f, models.AutoField)]
        made[model._meta.label] = [
            model.objects.create(**{{f.name: value(f, i) for f in fields}}) for i in range({ROWS})
        ]
    return made[model._meta.label]
for model in MigrationLoader(connection).project_state(("shop", "0001_initial")).apps.get_models():
    fill(model)
"""


def _migrations(code: str) -> int:
    return sum(
        isinstance(node, ast.ClassDef) and node.name == "Migration" for node in ast.parse(code).body
    )


def _is_model_code(code: str) -> bool:
    """A step may show how models.py changes; there is nothing to run in it."""
    body = ast.parse(code).body
    names = [n.name for n in body if isinstance(n, ast.ClassDef)]
    return not body or (bool(names) and "Migration" not in names)


def try_advice(case: Case, advice: CheckedAdvice, project: Path) -> tuple[str, str]:
    """(outcome, detail). Outcomes: ran, failed, rejected, no_migration."""
    if advice.steps_rejected:
        return "rejected", advice.steps_rejected
    steps = [s for s in advice.steps if not _is_model_code(s.code)]
    if not steps:
        return "no_migration", ""
    for number, step in enumerate(steps, 1):
        if (count := _migrations(step.code)) != 1:
            return "failed", f"step {number} defines {count} migrations"

    name = f"advice_{uuid.uuid4().hex}"
    options = "-c statement_timeout=30s -c lock_timeout=5s"
    options += " -c idle_in_transaction_session_timeout=60s"
    with psycopg.connect(autocommit=True, application_name="migrev-bench", options=options) as db:
        db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        env = {**os.environ, "PGDATABASE": name, "PGOPTIONS": options}
        migrate = [sys.executable, "manage.py", "migrate", "--verbosity=0"]
        try:
            write_base(case, project)
            run(migrate, project, env=env)
            run([sys.executable, "-c", _SEED], project, env=env)
            previous = "0001_initial"
            for number, step in enumerate(steps, 2):
                current = f"{number:04d}_step"
                # Generated steps cannot know the names of each other's files.
                chain = f'\n\nMigration.dependencies = [("shop", "{previous}")]\n'
                (project / "shop/migrations" / f"{current}.py").write_text(step.code + chain)
                previous = current
            try:
                run(migrate, project, env=env)
            except ToolError as exc:
                return "failed", str(exc).strip().splitlines()[-1]
            return "ran", ""
        finally:
            db.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
