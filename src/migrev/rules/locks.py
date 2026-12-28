"""L001-L006: operations that hold a lock while Postgres reads the whole table."""

from collections.abc import Iterator

from migrev.context import Step
from migrev.ddl import Constraint, Fact, Kind
from migrev.model import Severity
from migrev.rules.base import PG, Hit, rule

_ALTER_TABLE = PG + "sql-altertable.html"


def _constraints(step: Step, constraint: Constraint) -> Iterator[Fact]:
    """Constraints checked against existing rows under the lock taken to add them."""
    for fact in step.existing:
        if fact.constraint is constraint and not fact.not_valid:
            yield fact


@rule("L001", Severity.BLOCK, PG + "sql-createindex.html")
def index_without_concurrently(step: Step) -> Iterator[Hit]:
    for fact in step.existing:
        if fact.kind is Kind.CREATE_INDEX and not fact.concurrently:
            yield Hit(
                title=f"Index on {fact.table} is built without CONCURRENTLY",
                impact="Every INSERT, UPDATE and DELETE on the table waits until the build ends.",
                lock="SHARE",
                fix="""\
# In a migration of its own. If the index comes from db_index or a ForeignKey,
# set db_index=False there and declare the index in Meta.indexes.
from django.contrib.postgres.operations import AddIndexConcurrently

class Migration(migrations.Migration):
    atomic = False
    operations = [AddIndexConcurrently(model_name, index)]""",
            )


@rule("L002", Severity.BLOCK, PG + "sql-createindex.html")
def concurrently_in_transaction(step: Step) -> Iterator[Hit]:
    # New tables are not exempt: the statement fails whatever the table holds.
    if not any(f.concurrently for f in step.facts):
        return
    if step.migration.atomic or step.multi_statement:
        yield Hit(
            title="CONCURRENTLY runs inside a transaction",
            impact="Postgres rejects the statement, so the migration and the deploy fail.",
            fix="""\
# Keep this operation in a migration of its own. In RunSQL, pass one statement
# per list item: several statements in one string share a transaction.
class Migration(migrations.Migration):
    atomic = False""",
        )


@rule("L003", Severity.WARN, _ALTER_TABLE)
def foreign_key_validated_at_once(step: Step) -> Iterator[Hit]:
    for fact in _constraints(step, Constraint.FOREIGN_KEY):
        yield Hit(
            table=fact.table,
            title=f"Foreign key on {fact.table} is validated while writes are blocked",
            impact="Postgres checks every existing row, and both tables reject writes meanwhile.",
            lock="SHARE ROW EXCLUSIVE",
            fix=f"""\
# Migration 1: enforce the constraint for new rows only.
migrations.RunSQL(
    'ALTER TABLE "{fact.table}" ADD CONSTRAINT ... FOREIGN KEY (...) REFERENCES ... NOT VALID',
    reverse_sql='ALTER TABLE "{fact.table}" DROP CONSTRAINT ...',
)
# Migration 2: check existing rows without blocking writes.
migrations.RunSQL(
    'ALTER TABLE "{fact.table}" VALIDATE CONSTRAINT ...', reverse_sql=migrations.RunSQL.noop
)
# Wrap migration 1 in SeparateDatabaseAndState to keep Django's state in step.""",
        )


@rule("L004", Severity.BLOCK, _ALTER_TABLE)
def unique_constraint_builds_index(step: Step) -> Iterator[Hit]:
    for fact in _constraints(step, Constraint.UNIQUE):
        yield Hit(
            title=f"Constraint on {fact.table} builds its index under an exclusive lock",
            impact="Reads and writes wait for the whole index build; duplicates make it fail.",
            lock="ACCESS EXCLUSIVE",
            fix=f"""\
# Migration 1, with atomic = False:
migrations.RunSQL(
    'CREATE UNIQUE INDEX CONCURRENTLY "new_uniq" ON "{fact.table}" (...)',
    reverse_sql='DROP INDEX CONCURRENTLY "new_uniq"',
)
# Migration 2: attach the finished index, which is instant.
migrations.RunSQL(
    'ALTER TABLE "{fact.table}" ADD CONSTRAINT "new_uniq" UNIQUE USING INDEX "new_uniq"',
    reverse_sql='ALTER TABLE "{fact.table}" DROP CONSTRAINT "new_uniq"',
)
# Wrap migration 2 in SeparateDatabaseAndState to keep Django's state in step.""",
        )


@rule("L005", Severity.WARN, _ALTER_TABLE)
def check_validated_at_once(step: Step) -> Iterator[Hit]:
    for fact in _constraints(step, Constraint.CHECK):
        yield Hit(
            table=fact.table,
            title=f"CHECK on {fact.table} scans the table under an exclusive lock",
            impact="Reads and writes wait until Postgres has checked every existing row.",
            lock="ACCESS EXCLUSIVE",
            fix="""\
from django.contrib.postgres.operations import AddConstraintNotValid, ValidateConstraint

# Migration 1:
AddConstraintNotValid(model_name, constraint)
# Migration 2, separate so that the lock from migration 1 is released first:
ValidateConstraint(model_name, constraint_name)""",
        )


@rule("L006", Severity.BLOCK, _ALTER_TABLE)
def set_not_null(step: Step) -> Iterator[Hit]:
    for fact in step.existing:
        if fact.kind is Kind.SET_NOT_NULL:
            yield Hit(
                title=f"SET NOT NULL on {fact.table}.{fact.column} scans the table",
                impact="Reads and writes wait for a full scan, and a single NULL makes it fail.",
                lock="ACCESS EXCLUSIVE",
                fix=f"""\
from django.contrib.postgres.operations import AddConstraintNotValid, ValidateConstraint

not_null = models.CheckConstraint(
    condition=models.Q({fact.column}__isnull=False), name="{fact.column}_not_null"
)
# Migration 1:
AddConstraintNotValid(model_name, not_null)
# Migration 2, after filling existing NULLs in batches:
ValidateConstraint(model_name, "{fact.column}_not_null")
# Migration 3: the validated CHECK lets Postgres skip the scan.
migrations.AlterField(model_name, "{fact.column}", field_with_null_false)
migrations.RemoveConstraint(model_name, "{fact.column}_not_null")""",
            )
