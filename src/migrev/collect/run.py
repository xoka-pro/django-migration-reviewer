"""Build a bundle from a git range and a live, empty Postgres."""

import logging
from pathlib import Path

from migrev.collect.discover import changed_python_files, looks_like_migration
from migrev.collect.python_ops import split_operations
from migrev.collect.sql import run_worker
from migrev.model import Bundle, Migration, Operation

logger = logging.getLogger(__name__)


def collect(project_dir: Path, base: str, settings_module: str | None, python: str) -> Bundle:
    project_dir = project_dir.resolve()
    changes = changed_python_files(project_dir, base)
    data = run_worker(
        python, project_dir, settings_module, [(changes.root / p).resolve() for p in changes.paths]
    )

    migrations = []
    for item in data["migrations"]:
        path = Path(item["path"])
        relative = path.relative_to(changes.root).as_posix()
        fragments = split_operations(path.read_text(encoding="utf-8"), len(item["operations"]))
        migrations.append(
            Migration(
                app=item["app"],
                name=item["name"],
                path=relative,
                atomic=item["atomic"],
                is_new=relative in changes.added and not item["replaces"],
                operations=[
                    Operation(index=i, source=fragment.source, line=fragment.line, **operation)
                    for i, (operation, fragment) in enumerate(
                        zip(item["operations"], fragments, strict=True)
                    )
                ],
                collect_error=item["error"],
            )
        )

    # A migration Django did not load would otherwise vanish from the report.
    loaded = {m.path for m in migrations}
    for relative in changes.paths:
        if looks_like_migration(relative) and relative not in loaded:
            path = Path(relative)
            migrations.append(
                Migration(
                    app=path.parent.parent.name,
                    name=path.stem,
                    path=relative,
                    atomic=True,
                    operations=[],
                    collect_error="Django did not load this file; is the app in INSTALLED_APPS?",
                )
            )
    logger.info("collected migrations=%d base=%s", len(migrations), changes.base_sha)
    return Bundle(
        schema_version=1,
        base_sha=changes.base_sha,
        head_sha=changes.head_sha,
        django_version=data["django_version"],
        migrations=migrations,
    )
