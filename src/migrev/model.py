"""Data exchanged between the collect and review jobs."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class _Strict(BaseModel):
    # The bundle crosses a trust boundary, so unknown fields are an error.
    model_config = ConfigDict(extra="forbid", frozen=True)


class ColumnChange(_Strict):
    """Column types taken from Django's migration state.

    ``ALTER COLUMN ... TYPE`` only names the new type, so rules could not tell
    a widening from a narrowing without the old one.
    """

    table: str
    column: str
    old_type: str | None
    new_type: str | None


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
    collect_error: str | None = None


class Bundle(_Strict):
    schema_version: Literal[1]
    base_sha: str
    head_sha: str
    django_version: str
    migrations: list[Migration]
