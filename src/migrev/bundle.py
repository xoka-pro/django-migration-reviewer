"""Read a bundle written by the collect job. Its content is controlled by the PR author."""

import ast
from pathlib import Path

from pydantic import ValidationError

from migrev.errors import MigrevError
from migrev.model import Bundle

MAX_BYTES = 2 * 1024 * 1024


def load_bundle(path: Path) -> Bundle:
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
    except OSError as exc:
        raise MigrevError(f"cannot read the bundle: {exc}") from exc
    if len(raw) > MAX_BYTES:
        raise MigrevError(f"the bundle is larger than {MAX_BYTES} bytes")
    try:
        bundle = Bundle.model_validate_json(raw, strict=True)
        for migration in bundle.migrations:
            for operation in migration.operations:
                ast.parse(operation.source)
    except ValidationError as exc:
        # The input itself is left out: it is untrusted and may be huge.
        problems = "; ".join(
            f"{'.'.join(map(str, e['loc']))}: {e['msg']}"
            for e in exc.errors(include_input=False, include_url=False)[:5]
        )
        raise MigrevError(f"the bundle does not match the schema: {problems}") from exc
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        raise MigrevError("the bundle holds source code that does not parse") from exc
    return bundle
