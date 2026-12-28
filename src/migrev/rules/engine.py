"""Run every rule over a bundle. This module alone decides severity."""

import io
import re
import tokenize
from collections.abc import Collection
from itertools import groupby

from migrev.context import Step, build_steps
from migrev.ddl import Kind
from migrev.model import Bundle, Finding, Severity
from migrev.rules import dataloss, deploy, locks, rewrite, runpython  # noqa: F401  (register rules)
from migrev.rules.base import PG, REGISTRY, Hit

UNPARSED = "unparsed"
# Rules whose operations hold a strong lock for as long as Postgres reads or writes the table.
_HEAVY = {"L001", "L003", "L004", "L005", "L006", "R001", "R002", "D002"}
_SUPPRESSION = re.compile(r"#\s*migrev:\s*ignore\[([\w\s,]+)\]\s*reason=(\S.*)")

RULE_IDS = sorted({*REGISTRY, "L007", "P003"})


def analyze(
    bundle: Bundle,
    disable: Collection[str] = (),
    postgres_version: int = 17,
    large_tables: Collection[str] = (),
) -> list[Finding]:
    findings = []
    steps = build_steps(bundle)
    for _, group in groupby(steps, key=lambda s: (s.migration.app, s.migration.name)):
        for step, rule_id, severity, docs, hit in _check_migration(list(group)):
            if rule_id in disable:
                continue
            if severity is Severity.WARN and hit.table in large_tables:
                severity = Severity.BLOCK
            migration, operation = step.migration, step.operation
            findings.append(
                Finding(
                    rule_id=rule_id,
                    severity=severity,
                    migration=f"{migration.app}.{migration.name}",
                    operation_index=operation.index,
                    path=migration.path,
                    line=operation.line,
                    title=hit.title,
                    impact=hit.impact,
                    lock=hit.lock,
                    fix_template=hit.fix,
                    docs=docs.format(version=postgres_version),
                    suppressed=_suppressions(operation.source).get(rule_id),
                )
            )
    return findings


type _Result = tuple[Step, str, Severity, str, Hit]


def _check_migration(steps: list[Step]) -> list[_Result]:
    results: list[_Result] = []
    for step in steps:
        for rule in REGISTRY.values():
            # A dict drops identical hits, such as two statements on the same column.
            for hit in dict.fromkeys(rule.check(step)):
                results.append((step, rule.id, rule.severity, rule.docs, hit))
        for fact in step.facts:
            if fact.kind is Kind.UNPARSED:
                results.append((step, UNPARSED, Severity.INFO, PG, _unparsed(fact.text)))

    for step, hit in runpython.data_with_schema_change(steps):
        results.append((step, "P003", Severity.WARN, runpython.P003_DOCS, hit))

    heavy = [s for s in steps if any(r[0] is s and r[1] in _HEAVY for r in results)]
    if len(heavy) > 1 and heavy[0].migration.atomic:
        hit = Hit(
            title=f"{len(heavy)} slow operations share one transaction",
            impact="Locks are released only at commit, so the tables stay blocked for the sum "
            "of all these operations.",
            fix="# Put each of these operations in a migration of its own.",
        )
        docs = PG + "explicit-locking.html"
        results.append((heavy[-1], "L007", Severity.WARN, docs, hit))
    return results


def _unparsed(text: str) -> Hit:
    short = " ".join(text.split())[:80]
    return Hit(
        title=f"Statement not analysed: {short}",
        impact="No rule covers this statement, so its effect was not checked.",
        fix="# Review this statement by hand.",
    )


def _suppressions(source: str) -> dict[str, str]:
    """Rule id to reason. Only real comments count, never text inside a string."""
    if re.search(r"^class Migration\b", source, re.MULTILINE):
        # The operation could not be isolated, so a comment cannot be tied to it.
        return {}
    found: dict[str, str] = {}
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT and (match := _SUPPRESSION.match(token.string)):
            found |= {rule.strip(): match.group(2).strip() for rule in match.group(1).split(",")}
    return found
