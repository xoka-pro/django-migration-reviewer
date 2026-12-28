"""Runs inside the reviewed project's interpreter and prints nothing.

Usage: python _worker.py REQUEST.json RESPONSE.json

Imports only the standard library and Django, because the project's
environment does not have migrev installed. This file executes code from the
pull request (settings, apps, migrations) and must never see a secret.
"""

import json
import os
import re
import sys
from typing import Any


def _kind(operation: Any) -> str:
    """Name of the closest built-in operation class, so subclasses are recognised."""
    for cls in type(operation).__mro__:
        if cls.__module__.startswith(
            ("django.db.migrations.operations", "django.contrib.postgres.operations")
        ):
            return str(cls.__name__)
    return type(operation).__name__


def _column_type(state: Any, app_label: str, model_name: str, field: str, conn: Any) -> Any:
    model = state.apps.get_model(app_label, model_name)
    column = model._meta.get_field(field)
    return model._meta.db_table, column.column, column.db_parameters(connection=conn)["type"]


def _unvalidated_constraints(operations: list[Any]) -> set[str]:
    """Names of constraints that Django's state lists but Postgres never checked."""
    from django.contrib.postgres.operations import AddConstraintNotValid, ValidateConstraint
    from django.db.migrations.operations import RunSQL, SeparateDatabaseAndState

    names: set[str] = set()
    for operation in operations:
        if isinstance(operation, AddConstraintNotValid):
            names.add(operation.constraint.name)
        elif isinstance(operation, ValidateConstraint):
            names.discard(operation.name)
        elif isinstance(operation, SeparateDatabaseAndState):
            # The SQL is custom, so the constraint may well be NOT VALID.
            nested = operation.state_operations
            names |= {o.constraint.name for o in nested if hasattr(o, "constraint")}
            names -= _validated_by_sql(operation.database_operations)
        elif isinstance(operation, RunSQL):
            names -= _validated_by_sql([operation])
    return names


def _validated_by_sql(operations: list[Any]) -> set[str]:
    text = " ".join(str(getattr(operation, "sql", "")) for operation in operations)
    return set(re.findall(r'(?i)validate\s+constraint\s+"?(\w+)', text))


def _null_checked(model: Any, field: str, unvalidated: set[str]) -> bool:
    from django.db.models import CheckConstraint

    return any(
        isinstance(constraint, CheckConstraint)
        and constraint.name not in unvalidated
        and constraint.condition.connector == "AND"
        and not constraint.condition.negated
        and (f"{field}__isnull", False) in constraint.condition.children
        for constraint in model._meta.constraints
    )


def _patch_operations(recorded: list[dict[str, Any]], unvalidated: set[str], conn: Any) -> None:
    """Record column types, and make sure RunPython code is never called.

    Patching the classes also covers operations nested in SeparateDatabaseAndState,
    which Django would otherwise really execute while collecting SQL.
    """
    from django.db.migrations.operations import AddField, AlterField, RunPython, RunSQL

    def skip(self: Any, app_label: str, editor: Any, from_state: Any, to_state: Any) -> None:
        return None

    RunPython.database_forwards = skip

    def recording(original: Any, has_old: bool) -> Any:
        def forwards(self: Any, app_label: str, editor: Any, from_state: Any, to_state: Any) -> Any:
            table, column, new = _column_type(to_state, app_label, self.model_name, self.name, conn)
            if column is None:  # many-to-many: the data lives in a table of its own
                return original(self, app_label, editor, from_state, to_state)
            change = {"table": table, "column": column, "old_type": None, "new_type": new}
            if has_old:
                _, _, change["old_type"] = _column_type(
                    from_state, app_label, self.model_name, self.name, conn
                )
                model = from_state.apps.get_model(app_label, self.model_name)
                change["null_checked"] = _null_checked(model, self.name, unvalidated)
            recorded.append(change)
            return original(self, app_label, editor, from_state, to_state)

        return forwards

    original_run_sql = RunSQL.database_forwards

    def run_sql(self: Any, app_label: str, editor: Any, from_state: Any, to_state: Any) -> Any:
        """Raw SQL names no old type, so look up every column it may be about."""
        text = str(self.sql)
        for model in from_state.apps.get_models(include_auto_created=True):
            if model._meta.db_table not in text:
                continue
            for field in model._meta.local_concrete_fields:
                if field.column in text:
                    recorded.append(
                        {
                            "table": model._meta.db_table,
                            "column": field.column,
                            "old_type": field.db_parameters(connection=conn)["type"],
                            "new_type": None,
                            "null_checked": _null_checked(model, field.name, unvalidated),
                        }
                    )
        return original_run_sql(self, app_label, editor, from_state, to_state)

    RunSQL.database_forwards = run_sql
    AddField.database_forwards = recording(AddField.database_forwards, False)
    AlterField.database_forwards = recording(AlterField.database_forwards, True)


def _collect_operations(
    migration: Any,
    earlier: list[Any],
    state: Any,
    conn: Any,
    recorded: list[dict[str, Any]],
    unvalidated: set[str],
) -> list[dict[str, Any]]:
    """Same steps as ``sqlmigrate``, but each statement keeps its operation.

    Django defers indexes and foreign keys to the end of the migration, so
    cutting the text output of ``sqlmigrate`` would blame the last operation.
    """
    result: list[dict[str, Any]] = []
    owners: list[tuple[Any, int]] = []
    # atomic=False: concurrent operations refuse to produce SQL inside a
    # transaction. The real flag is reported separately on the migration.
    with conn.schema_editor(collect_sql=True, atomic=False) as editor:
        for index, operation in enumerate(migration.operations):
            recorded.clear()
            unvalidated.clear()
            unvalidated |= _unvalidated_constraints([*earlier, *migration.operations[:index]])
            start = len(editor.collected_sql)
            if operation.reduces_to_sql:
                old_state = state.clone()
                operation.state_forwards(migration.app_label, state)
                operation.database_forwards(migration.app_label, editor, old_state, state)
            result.append(
                {
                    "kind": _kind(operation),
                    "description": str(operation.describe()),
                    "sql": list(editor.collected_sql[start:]),
                    "columns": list(recorded),
                }
            )
            known = [statement for statement, _ in owners]
            owners += [
                (statement, index)
                for statement in editor.deferred_sql
                if not any(statement is k for k in known)
            ]
        for statement in editor.deferred_sql:
            owner = next(index for known, index in owners if known is statement)
            start = len(editor.collected_sql)
            editor.execute(statement, None)
            result[owner]["sql"] += editor.collected_sql[start:]
        editor.deferred_sql = []
    return result


def collect(request: dict[str, Any]) -> dict[str, Any]:
    if request["settings_module"]:
        os.environ["DJANGO_SETTINGS_MODULE"] = request["settings_module"]
    sys.path.insert(0, request["project_dir"])

    import django
    from django.db import connection
    from django.db.migrations.loader import MigrationLoader

    django.setup()
    if connection.vendor != "postgresql":
        raise RuntimeError(
            f"the default database must be PostgreSQL, this project uses {connection.vendor}"
        )
    loader = MigrationLoader(connection, replace_migrations=False)

    wanted = set(request["paths"])
    selected = {}
    for key, migration in loader.disk_migrations.items():
        path = os.path.realpath(sys.modules[type(migration).__module__].__file__ or "")
        if path in wanted:
            selected[key] = path

    # Dependencies first, so rules can see what earlier migrations created.
    order: list[Any] = []
    for key in sorted(selected):
        order += [k for k in loader.graph.forwards_plan(key) if k in selected and k not in order]

    recorded: list[dict[str, Any]] = []
    unvalidated: set[str] = set()
    _patch_operations(recorded, unvalidated, connection)
    migrations = []
    for key in order:
        migration = loader.disk_migrations[key]
        entry = {
            "app": key[0],
            "name": key[1],
            "path": selected[key],
            "atomic": migration.atomic,
            "replaces": bool(migration.replaces),
            "operations": [],
            "error": None,
        }
        try:
            state = loader.project_state(key, at_end=False)
            earlier = [
                operation
                for ancestor in loader.graph.forwards_plan(key)
                if ancestor != key
                for operation in loader.graph.nodes[ancestor].operations
            ]
            entry["operations"] = _collect_operations(
                migration, earlier, state, connection, recorded, unvalidated
            )
        except Exception as exc:  # reported per migration, never swallowed
            entry["error"] = f"{type(exc).__name__}: {exc}"
        migrations.append(entry)
    return {"django_version": django.get_version(), "migrations": migrations}


def main() -> None:
    with open(sys.argv[1], encoding="utf-8") as handle:
        request = json.load(handle)
    # Drop this file's directory: its siblings must not shadow project modules.
    sys.path.pop(0)
    try:
        response = collect(request)
    except (Exception, SystemExit) as exc:
        response = {"error": f"{type(exc).__name__}: {exc}"}
    with open(sys.argv[2], "w", encoding="utf-8") as handle:
        json.dump(response, handle)


if __name__ == "__main__":
    main()
