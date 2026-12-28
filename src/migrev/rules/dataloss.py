"""D001-D002: operations that can destroy data."""

from collections.abc import Iterator

from migrev.context import Step
from migrev.ddl import Kind
from migrev.model import Severity
from migrev.pgtypes import Change
from migrev.rules.base import PG, Hit, rule
from migrev.rules.rewrite import type_changes


@rule("D001", Severity.BLOCK, PG + "ddl-alter.html")
def drop_column_or_table(step: Step) -> Iterator[Hit]:
    for fact in step.existing:
        if fact.kind in {Kind.DROP_COLUMN, Kind.DROP_TABLE}:
            is_column = fact.kind is Kind.DROP_COLUMN
            target = f"{fact.table}.{fact.column}" if is_column else fact.table
            operation = "RemoveField" if is_column else "DeleteModel"
            yield Hit(
                title=f"{target} is dropped",
                impact="The data is gone, and processes still running the previous release "
                "fail on every query that names it.",
                lock="ACCESS EXCLUSIVE",
                fix=f"""\
# Release 1: remove it from the code and from Django's state only.
# A NOT NULL column also needs a database default or DROP NOT NULL first.
migrations.SeparateDatabaseAndState(state_operations=[migrations.{operation}(...)])
# Release 2, once no process runs the old code: drop it in the database with RunSQL and
# mark the line: # migrev: ignore[D001] reason=unused since release 1""",
            )


@rule("D002", Severity.BLOCK, PG + "sql-altertable.html")
def narrowing_type(step: Step) -> Iterator[Hit]:
    for fact, old, new, change in type_changes(step):
        if change is Change.NARROW:
            yield Hit(
                title=f"{fact.table}.{fact.column} narrows from {old} to {new}",
                impact="Existing values may be rejected, which fails the deploy, or lose "
                "precision. The table is scanned or rewritten under the lock.",
                lock="ACCESS EXCLUSIVE",
                fix=f"""\
# First count the rows that do not fit the new type.
# Then add a new column "{fact.column}_new" of type {new}, write to both, backfill in
# batches, switch reads, and drop the old column in a later release.""",
            )
