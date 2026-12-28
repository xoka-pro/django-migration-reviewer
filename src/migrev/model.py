"""Data exchanged between the collect and review jobs."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict


class _Strict(BaseModel):
    # The bundle crosses a trust boundary, so unknown fields are an error.
    model_config = ConfigDict(extra="forbid", frozen=True)


class Severity(StrEnum):
    BLOCK = "block"
    WARN = "warn"
    INFO = "info"


class ColumnChange(_Strict):
    """Column types taken from Django's migration state.

    ``ALTER COLUMN ... TYPE`` only names the new type, so rules could not tell
    a widening from a narrowing without the old one.
    """

    table: str
    column: str
    old_type: str | None
    new_type: str | None
    # A validated CHECK (column IS NOT NULL) existed before this operation.
    null_checked: bool = False


class Operation(_Strict):
    index: int
    kind: str
    description: str
    sql: list[str]
    source: str
    line: int
    columns: list[ColumnChange] = []


class Migration(_Strict):
    app: str
    name: str
    path: str
    atomic: bool
    operations: list[Operation]
    # False for edited or squashed migrations: production may already have their tables.
    is_new: bool = True
    collect_error: str | None = None


class Bundle(_Strict):
    schema_version: Literal[1]
    base_sha: str
    head_sha: str
    django_version: str
    migrations: list[Migration]


class Finding(_Strict):
    rule_id: str
    severity: Severity
    migration: str
    operation_index: int
    path: str
    line: int
    title: str
    impact: str
    lock: str | None
    fix_template: str
    docs: str
    suppressed: str | None = None
