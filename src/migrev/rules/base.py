"""Rule registry. Rules yield hits; the engine turns them into findings."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass

from migrev.context import Step
from migrev.model import Severity

PG = "https://www.postgresql.org/docs/{version}/"
DJANGO = "https://docs.djangoproject.com/en/stable/"


@dataclass(frozen=True, slots=True)
class Hit:
    title: str
    impact: str
    fix: str
    lock: str | None = None
    table: str | None = None  # set when the finding is about exactly one table


Check = Callable[[Step], Iterator[Hit]]


@dataclass(frozen=True, slots=True)
class Rule:
    id: str
    severity: Severity
    docs: str
    check: Check


REGISTRY: dict[str, Rule] = {}


def rule(rule_id: str, severity: Severity, docs: str) -> Callable[[Check], Check]:
    def register(check: Check) -> Check:
        REGISTRY[rule_id] = Rule(rule_id, severity, docs, check)
        return check

    return register
