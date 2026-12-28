"""Facts about the whole pull request that a single statement cannot show."""

from dataclasses import dataclass, field, replace

from migrev.ddl import Constraint, Fact, Kind, facts, split_statements
from migrev.model import Bundle, Migration, Operation


@dataclass(frozen=True, slots=True)
class Step:
    """One operation with everything rules need to judge it."""

    migration: Migration
    operation: Operation
    facts: list[Fact]  # every statement
    existing: list[Fact]  # only those that touch a table that existed before the PR
    # A CONCURRENTLY statement shares its string with others, so it runs in a transaction.
    multi_statement: bool


@dataclass(slots=True)
class _Tables:
    created: set[str] = field(default_factory=set)
    # (table, column) pairs proven to hold no NULLs
    not_null: set[tuple[str, str]] = field(default_factory=set)
    # NOT VALID constraints: (table, name) -> (fact, migration that added it)
    pending: dict[tuple[str, str], tuple[Fact, Migration]] = field(default_factory=dict)


def build_steps(bundle: Bundle) -> list[Step]:
    tables = _Tables()
    steps = []
    for migration in bundle.migrations:
        for operation in migration.operations:
            found: list[Fact] = []
            existing: list[Fact] = []
            for raw in (f for sql in operation.sql for f in facts(sql)):
                fact = _resolve(raw, migration, operation, tables)
                found.append(fact)
                if fact.table not in tables.created:
                    existing.append(fact)
                _remember(fact, migration, tables)
            multi = any(
                len(split_statements(sql)) > 1 and any(f.concurrently for f in facts(sql))
                for sql in operation.sql
            )
            steps.append(Step(migration, operation, found, existing, multi))
    return _drop_defaults(steps)


def _resolve(fact: Fact, migration: Migration, operation: Operation, tables: _Tables) -> Fact:
    key = (fact.table, fact.name)
    if fact.kind is Kind.VALIDATE_CONSTRAINT and key in tables.pending:
        added, added_in = tables.pending[key]
        if added_in is migration and migration.atomic:
            # The lock from ADD CONSTRAINT is still held, so NOT VALID gained nothing.
            return replace(fact, constraint=added.constraint)
    if fact.kind is Kind.SET_NOT_NULL:
        proven = (fact.table, fact.column) in tables.not_null or any(
            c.null_checked
            for c in operation.columns
            if (c.table, c.column) == (fact.table, fact.column)
        )
        if proven:
            return replace(fact, kind=Kind.HARMLESS)
    return fact


def _remember(fact: Fact, migration: Migration, tables: _Tables) -> None:
    match fact.kind:
        case Kind.CREATE_TABLE if migration.is_new:
            tables.created.add(fact.table)
        case Kind.RENAME_TABLE if fact.table in tables.created:
            tables.created.add(fact.name)
        case Kind.DROP_TABLE:
            tables.created.discard(fact.table)
        case Kind.ADD_CONSTRAINT if fact.not_valid:
            tables.pending[fact.table, fact.name] = (fact, migration)
        case Kind.ADD_CONSTRAINT if fact.constraint is Constraint.CHECK and fact.not_null_column:
            tables.not_null.add((fact.table, fact.not_null_column))
        case Kind.VALIDATE_CONSTRAINT if (fact.table, fact.name) in tables.pending:
            added, _ = tables.pending[fact.table, fact.name]
            if added.not_null_column:
                tables.not_null.add((fact.table, added.not_null_column))


def _drop_defaults(steps: list[Step]) -> list[Step]:
    """Clear ``has_default`` on columns whose default does not survive the pull request."""
    final: dict[tuple[str, str], bool] = {}
    for fact in (f for step in steps for f in step.facts):
        if fact.kind in {Kind.ADD_COLUMN, Kind.SET_DEFAULT, Kind.DROP_DEFAULT}:
            final[fact.table, fact.column] = fact.kind is Kind.SET_DEFAULT or fact.has_default

    def settle(fact: Fact) -> Fact:
        if fact.kind is not Kind.ADD_COLUMN:
            return fact
        return replace(fact, has_default=final[fact.table, fact.column])

    return [
        replace(s, facts=[*map(settle, s.facts)], existing=[*map(settle, s.existing)])
        for s in steps
    ]
