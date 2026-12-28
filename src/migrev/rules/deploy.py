"""C001-C002: schema the previous release cannot work with during a rolling deploy."""

from collections.abc import Iterator

from migrev.context import Step
from migrev.ddl import Kind
from migrev.model import Severity
from migrev.rules.base import DJANGO, PG, Hit, rule


@rule("C001", Severity.BLOCK, PG + "ddl-alter.html")
def rename(step: Step) -> Iterator[Hit]:
    for fact in step.existing:
        if fact.kind is Kind.RENAME_COLUMN:
            old, keep = f"{fact.table}.{fact.column}", f'db_column="{fact.column}" on the field'
        elif fact.kind is Kind.RENAME_TABLE:
            old, keep = fact.table, f'db_table = "{fact.table}" in the model\'s Meta'
        else:
            continue
        yield Hit(
            title=f"{old} is renamed to {fact.name}",
            impact="Processes still running the previous release query the old name and fail.",
            lock="ACCESS EXCLUSIVE",
            fix=f"""\
# Rename in Python only, and keep the database name: set {keep}.
# If the database name must change: add the new one, write to both, backfill,
# switch reads, then drop the old one in a later release.""",
        )


@rule("C002", Severity.BLOCK, DJANGO + "ref/models/fields/#db-default")
def required_column_without_default(step: Step) -> Iterator[Hit]:
    for fact in step.existing:
        if fact.kind is Kind.ADD_COLUMN and not fact.nullable and not fact.has_default:
            yield Hit(
                title=f"{fact.table}.{fact.column} is NOT NULL with no default in the database",
                impact="Processes still running the previous release do not know the column, "
                "so each of their INSERTs fails.",
                fix="""\
# Django's default= lives in Python only. Keep one in the database (Django 5.0+):
migrations.AddField(model_name, name, field_with_db_default)
# Or add the column with null=True and make it required in a later release.""",
            )
