"""Machine-readable report."""

import json

from migrev.model import Severity
from migrev.report import Review


def render(review: Review) -> str:
    return json.dumps(
        {
            "schema_version": 1,
            "base_sha": review.bundle.base_sha,
            "head_sha": review.bundle.head_sha,
            "migrations_checked": len(review.bundle.migrations) - len(review.errors),
            "counts": {s.value: review.count(s) for s in Severity},
            "errors": [{"path": path, "error": error} for path, error in review.errors],
            "findings": [f.model_dump(mode="json") for f in review.findings],
            "advice": {name: a.model_dump(mode="json") for name, a in review.advice.items()},
        },
        indent=2,
        ensure_ascii=False,
    )
