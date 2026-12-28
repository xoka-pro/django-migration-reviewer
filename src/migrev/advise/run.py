"""One model call per migration that has findings."""

import logging
import re
import threading
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from importlib import resources

from migrev.advise.client import LLMClient, LLMError, LLMRequest
from migrev.advise.schema import CheckedAdvice, Reply
from migrev.advise.validate import problem
from migrev.model import Bundle, Finding, Migration

PROMPT_VERSION = "advice-1"
_CONCURRENCY = 4
_MAX_NOTES = 3
# A pull request must not be able to spend the budget on one enormous migration.
_MAX_PROMPT_CHARS = 100_000

logger = logging.getLogger("migrev.advise")


@cache
def system_prompt() -> str:
    return resources.files("migrev").joinpath("prompts/advice.md").read_text(encoding="utf-8")


def build_prompt(
    migration: Migration, findings: Sequence[Finding], django_version: str, postgres_version: int
) -> str:
    parts = [f"Migration {migration.app}.{migration.name}, atomic = {migration.atomic}"]
    # Patch releases do not change the advice, but would invalidate recorded answers.
    parts.append(f"Django {'.'.join(django_version.split('.')[:2])}")
    for finding in findings:
        parts.append(
            f"Finding {finding.rule_id} ({finding.severity}) on operation "
            f"{finding.operation_index}: {finding.title}\n{finding.impact}\n"
            f"Lock: {finding.lock or 'none'}\nTemplate of the safe way:\n{finding.fix_template}"
        )
    for operation in migration.operations:
        sql = "\n".join(operation.sql) or "(none)"
        parts.append(
            f"Operation {operation.index}, {operation.kind}:\n{operation.source}\nSQL:\n{sql}"
        )
    # The data must not be able to close its own tag.
    data = re.sub(r"<(?=\s*/?\s*untrusted_data)", "&lt;", "\n\n".join(parts), flags=re.IGNORECASE)
    return (
        f"PostgreSQL {postgres_version}.\n\n<untrusted_data>\n{data}\n</untrusted_data>\n\n"
        "Write the advice for this migration."
    )


def _check(reply: Reply, model: str) -> CheckedAdvice:
    advice = reply.advice
    rejected = next((p for step in advice.steps if (p := problem(step.code))), None)
    return CheckedAdvice(
        summary=advice.summary,
        steps=[] if rejected else advice.steps,
        steps_rejected=rejected,
        additional_notes=advice.additional_notes[:_MAX_NOTES],
        model=model,
        prompt_version=PROMPT_VERSION,
        usage=reply.usage,
    )


def advise(
    bundle: Bundle,
    findings: Sequence[Finding],
    client: LLMClient,
    *,
    model: str,
    postgres_version: int,
    max_cost_usd: float,
) -> dict[str, CheckedAdvice]:
    """Advice by ``app.name``. Migrations without a usable answer are left out."""
    spent = 0.0
    lock = threading.Lock()

    def one(migration: Migration) -> CheckedAdvice | None:
        nonlocal spent
        name = f"{migration.app}.{migration.name}"
        relevant = [f for f in findings if f.migration == name and f.suppressed is None]
        prompt = build_prompt(migration, relevant, bundle.django_version, postgres_version)
        if len(prompt) > _MAX_PROMPT_CHARS:
            logger.warning("migration=%r skipped: too long for the model", name)
            return None
        with lock:
            if spent >= max_cost_usd:
                logger.warning("migration=%r skipped: MAX_COST_USD=%s reached", name, max_cost_usd)
                return None
        try:
            reply = client.complete(LLMRequest(model, system_prompt(), prompt))
        except LLMError as exc:
            logger.warning("migration=%r no advice: %r", name, str(exc))
            return None
        usage = reply.usage
        with lock:
            spent += usage.cost_usd
        logger.info(
            "migration=%r model=%s prompt=%s input_tokens=%d output_tokens=%d cost_usd=%.4f "
            "latency_s=%.1f",
            *(name, model, PROMPT_VERSION, usage.input_tokens, usage.output_tokens),
            *(usage.cost_usd, usage.latency_s),
        )
        advice = _check(reply, model)
        if advice.steps_rejected:
            logger.warning("migration=%r steps thrown away: %r", name, advice.steps_rejected)
        return advice

    affected = {f.migration for f in findings if f.suppressed is None}
    todo = [m for m in bundle.migrations if f"{m.app}.{m.name}" in affected]
    with ThreadPoolExecutor(_CONCURRENCY) as pool:
        results = list(pool.map(one, todo))
    return {f"{m.app}.{m.name}": a for m, a in zip(todo, results, strict=True) if a is not None}
