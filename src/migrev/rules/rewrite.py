"""R001-R002: operations that make Postgres write the whole table again."""

from collections.abc import Iterator

from migrev.context import Step
from migrev.ddl import Fact, Kind
from migrev.model import Severity
from migrev.pgtypes import Change, classify
from migrev.rules.base import PG, Hit, rule


def type_changes(step: Step) -> Iterator[tuple[Fact, str | None, str, Change]]:
    for fact in step.existing:
        if fact.kind is Kind.ALTER_TYPE:
            key = (fact.table, fact.column)
            known = [c for c in step.operation.columns if (c.table, c.column) == key]
            old = known[0].old_type if known else None
            new = (known[0].new_type if known else None) or fact.new_type
            yield fact, old, new, classify(old, new)


@rule("R001", Severity.BLOCK, PG + "sql-altertable.html")
def type_change_rewrites_table(step: Step) -> Iterator[Hit]:
    for fact, old, new, change in type_changes(step):
        if change is Change.REWRITE:
            yield Hit(
                title=f"{fact.table}.{fact.column} changes type from {old or 'unknown'} to {new}",
                impact="Postgres rewrites the table and its indexes; reads and writes wait."
                + ("" if old else " The old type is unknown, so the worst case is assumed."),
                lock="ACCESS EXCLUSIVE",
                fix=f"""\
# Release 1: add a nullable column "{fact.column}_new" of type {new}, write to both columns.
# Then backfill "{fact.column}_new" in batches, in a separate non-atomic migration.
# Release 2: read from "{fact.column}_new" and stop writing to "{fact.column}".
# Release 3: drop "{fact.column}".""",
            )


@rule("R002", Severity.BLOCK, PG + "sql-altertable.html")
def volatile_default(step: Step) -> Iterator[Hit]:
    for fact in step.existing:
        if fact.kind is Kind.ADD_COLUMN and fact.per_row_value:
            yield Hit(
                title=f"New column {fact.table}.{fact.column} needs a value computed per row",
                impact="Postgres rewrites the whole table; reads and writes wait until it is done.",
                lock="ACCESS EXCLUSIVE",
                fix=f"""\
# Migration 1: add "{fact.column}" with null=True and no database default.
# Migration 2: set the database default, which applies to new rows only.
migrations.RunSQL(
    'ALTER TABLE "{fact.table}" ALTER COLUMN "{fact.column}" SET DEFAULT ...',
    reverse_sql='ALTER TABLE "{fact.table}" ALTER COLUMN "{fact.column}" DROP DEFAULT',
)
# Migration 3, non-atomic: fill existing rows in batches.""",
            )
