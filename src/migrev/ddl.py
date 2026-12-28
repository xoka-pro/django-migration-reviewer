"""Turn SQL statements into flat facts that rules can match on."""

import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum, auto

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.tokenizer_core import Token, TokenType

# sqlglot warns on stderr for every statement it keeps as raw text; we report those ourselves.
logging.getLogger("sqlglot").setLevel(logging.ERROR)


class Kind(StrEnum):
    CREATE_TABLE = auto()
    DROP_TABLE = auto()
    RENAME_TABLE = auto()
    ADD_COLUMN = auto()
    DROP_COLUMN = auto()
    RENAME_COLUMN = auto()
    ALTER_TYPE = auto()
    SET_NOT_NULL = auto()
    SET_DEFAULT = auto()
    DROP_DEFAULT = auto()
    CREATE_INDEX = auto()
    ADD_CONSTRAINT = auto()
    VALIDATE_CONSTRAINT = auto()
    MODIFY_ROWS = auto()
    CONCURRENT_OTHER = auto()  # DROP INDEX or REINDEX with CONCURRENTLY
    HARMLESS = auto()
    UNPARSED = auto()


class Constraint(StrEnum):
    FOREIGN_KEY = auto()
    CHECK = auto()
    UNIQUE = auto()  # also PRIMARY KEY and EXCLUDE: all build an index


@dataclass(frozen=True, slots=True)
class Fact:
    kind: Kind
    text: str
    table: str = ""
    name: str = ""  # constraint or index name, or the new name in a rename
    column: str = ""
    concurrently: bool = False
    constraint: Constraint | None = None
    not_valid: bool = False
    not_null_column: str = ""  # set when a CHECK proves this column has no NULLs
    new_type: str = ""
    nullable: bool = True
    has_default: bool = False
    per_row_value: bool = False  # Postgres must compute a value for each existing row
    batched: bool = False


_HARMLESS = re.compile(
    r"""(?ix)^(
        set\s | reset\s | comment\s | analyze\b | select\s | grant\s | revoke\s
      | create\s+(extension|sequence|type|schema|or\s+replace\s+function|function)\s
      | alter\s+(sequence|index|type|extension)\s | drop\s+(index|sequence|extension|function)\s
      | insert\s
    )"""
)
_ALTER_TABLE = re.compile(
    r'(?is)^(alter\s+table\s+(?:if\s+exists\s+)?(?:only\s+)?(?:"[^"]+"|\w+)(?:\.(?:"[^"]+"|\w+))?)\s+'
)
_UNNAMED_CONSTRAINT = re.compile(r"(?i)^add\s+(?=(check|unique|foreign|exclude|primary)\b)")
_VALIDATE = re.compile(r'(?i)^validate\s+constraint\s+"?(\w+)')
_USING_INDEX = re.compile(r"(?i)^add\s+constraint\s+.*\b(unique|primary\s+key)\s+using\s+index\b")
_HARMLESS_ACTION = re.compile(
    r"(?i)^(drop\s+constraint|rename\s+constraint|set\s+\(|reset\s+\(|owner\s+to"
    r"|alter\s+(column\s+)?\S+\s+(drop\s+not\s+null|set\s+statistics|set\s+storage))"
)

# Defaults evaluated once per statement. Any other function counts as volatile.
_STABLE_FUNCTIONS = {
    "array",
    "coalesce",
    "concat",
    "current_date",
    "current_timestamp",
    "current_user",
    "currentdate",
    "currenttimestamp",
    "currentuser",
    "jsonb_build_array",
    "jsonb_build_object",
    "localtimestamp",
    "lower",
    "md5",
    "now",
    "statement_timestamp",
    "transaction_timestamp",
    "upper",
}
_SERIAL = {
    exp.DataType.Type.SERIAL,
    exp.DataType.Type.BIGSERIAL,
    exp.DataType.Type.SMALLSERIAL,
}


def split_statements(sql: str) -> list[str]:
    """Split on semicolons outside strings, comments and dollar quotes."""
    try:
        tokens = sqlglot.tokenize(sql, dialect="postgres")
    except SqlglotError:
        return [sql.strip()]
    return _split(sql, tokens, TokenType.SEMICOLON)


def _split(text: str, tokens: list[Token], separator: TokenType) -> list[str]:
    parts: list[str] = []
    depth = 0
    current: list[Token] = []
    for token in tokens:
        depth += {TokenType.L_PAREN: 1, TokenType.R_PAREN: -1}.get(token.token_type, 0)
        if token.token_type is separator and depth == 0:
            if current:
                parts.append(text[current[0].start : current[-1].end + 1])
            current = []
        else:
            current.append(token)
    if current:
        parts.append(text[current[0].start : current[-1].end + 1])
    return parts


def facts(sql: str) -> list[Fact]:
    return [fact for statement in split_statements(sql) for fact in _statement(statement)]


def _statement(text: str) -> Iterator[Fact]:
    if match := _ALTER_TABLE.match(text):
        # One action at a time: sqlglot gives up on some multi-action statements.
        rest = text[match.end() :]
        try:
            actions = _split(rest, sqlglot.tokenize(rest, dialect="postgres"), TokenType.COMMA)
        except SqlglotError:
            actions = [rest]
        for action in actions:
            yield from _alter_action(match.group(1), action, text)
        return
    if re.match(r"(?i)^(drop\s+index|reindex\b.*)\s+concurrently\b", text):
        yield Fact(Kind.CONCURRENT_OTHER, text, concurrently=True)
        return
    tree = _parse(text)
    match tree:
        case exp.Create() if tree.kind == "INDEX":
            index = tree.this
            yield Fact(
                Kind.CREATE_INDEX,
                text,
                table=_table(index.args.get("table")),
                name=index.name,
                concurrently=bool(tree.args.get("concurrently")),
            )
        case exp.Create() if tree.kind == "TABLE":
            # IF NOT EXISTS does not prove that the table is new.
            kind = Kind.HARMLESS if tree.args.get("exists") else Kind.CREATE_TABLE
            yield Fact(kind, text, table=_table(tree.find(exp.Table)))
        case exp.Drop() if tree.args.get("kind") == "TABLE":
            for table in tree.args["tables"]:
                yield Fact(Kind.DROP_TABLE, text, table=_table(table))
        case exp.Update() | exp.Delete():
            yield Fact(
                Kind.MODIFY_ROWS,
                text,
                table=_table(tree.find(exp.Table)),
                batched=_is_batched(tree),
            )
        case _:
            yield Fact(Kind.HARMLESS if _HARMLESS.match(text) else Kind.UNPARSED, text)


def _parse(text: str) -> exp.Expr | None:
    try:
        return sqlglot.parse_one(text, dialect="postgres")
    except SqlglotError:
        return None


def _table(node: exp.Expr | None) -> str:
    if not isinstance(node, exp.Table):
        return ""
    return node.name if node.db in {"", "public"} else f"{node.db}.{node.name}"


def _is_batched(tree: exp.Expr) -> bool:
    """True when the WHERE clause limits rows by key or by a LIMIT subquery."""
    where = tree.args.get("where")
    if where is None:
        return False
    return where.find(exp.Limit) is not None or any(
        column.name in {"id", "pk"}
        and isinstance(column.parent, exp.EQ | exp.In | exp.Between | exp.LT | exp.LTE)
        for column in where.find_all(exp.Column)
    )


def _alter_action(head: str, action: str, text: str) -> Iterator[Fact]:
    table = _table(exp.maybe_parse(f"{head} ADD x int", dialect="postgres").this)
    if match := _VALIDATE.match(action):
        yield Fact(Kind.VALIDATE_CONSTRAINT, text, table=table, name=match.group(1))
        return
    if _USING_INDEX.match(action) or _HARMLESS_ACTION.match(action):
        yield Fact(Kind.HARMLESS, text, table=table)
        return
    action = _UNNAMED_CONSTRAINT.sub("ADD CONSTRAINT unnamed ", action)
    tree = _parse(f"{head} {action}")
    parsed = tree.args.get("actions") if isinstance(tree, exp.Alter) else None
    if tree is None or not parsed:
        yield Fact(Kind.UNPARSED, text, table=table)
        return
    node = parsed[0]
    match node:
        case exp.ColumnDef():
            yield from _add_column(node, table, text)
        case exp.AddConstraint():
            yield _add_constraint(node, table, text, bool(tree.args.get("not_valid")))
        case exp.AlterColumn():
            yield _alter_column(node, table, text)
        case exp.Drop() if node.args.get("kind") == "COLUMN":
            yield Fact(Kind.DROP_COLUMN, text, table=table, column=node.args["tables"][0].name)
        case exp.RenameColumn():
            new = node.args["to"].name
            yield Fact(Kind.RENAME_COLUMN, text, table=table, column=node.this.name, name=new)
        case exp.AlterRename():
            yield Fact(Kind.RENAME_TABLE, text, table=table, name=_table(node.this))
        case _:
            yield Fact(Kind.UNPARSED, text, table=table)


def _alter_column(node: exp.AlterColumn, table: str, text: str) -> Fact:
    column = node.this.name
    if dtype := node.args.get("dtype"):
        new_type = dtype.sql(dialect="postgres")
        return Fact(Kind.ALTER_TYPE, text, table=table, column=column, new_type=new_type)
    if node.args.get("allow_null") is False:
        return Fact(Kind.SET_NOT_NULL, text, table=table, column=column)
    if node.args.get("default") is not None:
        return Fact(Kind.SET_DEFAULT, text, table=table, column=column)
    if node.args.get("drop") and node.args.get("allow_null") is None:
        return Fact(Kind.DROP_DEFAULT, text, table=table, column=column)
    return Fact(Kind.UNPARSED, text, table=table, column=column)


def _add_constraint(node: exp.AddConstraint, table: str, text: str, not_valid: bool) -> Fact:
    outer = node.expressions[0]
    name = outer.name if isinstance(outer, exp.Constraint) else ""
    body = outer.expressions[0] if isinstance(outer, exp.Constraint) else outer
    not_null = ""
    match body:
        case exp.ForeignKey():
            constraint = Constraint.FOREIGN_KEY
        case exp.CheckColumnConstraint():
            constraint = Constraint.CHECK
            not_null = _not_null_column(body.this)
        case _:
            constraint = Constraint.UNIQUE
    return Fact(
        Kind.ADD_CONSTRAINT,
        text,
        table=table,
        name=name,
        constraint=constraint,
        not_valid=not_valid,
        not_null_column=not_null,
    )


def _not_null_column(condition: exp.Expr) -> str:
    match condition.unnest():
        case exp.Is(this=exp.Column() as column, expression=exp.Null()) as test:
            return column.name if test.args.get("negate") else ""
        case exp.Not(this=inner) if not inner.unnest().args.get("negate"):
            match inner.unnest():
                case exp.Is(this=exp.Column() as column, expression=exp.Null()):
                    return column.name
    return ""


def _add_column(node: exp.ColumnDef, table: str, text: str) -> Iterator[Fact]:
    column = node.name
    kinds = [c.args.get("kind") for c in node.args.get("constraints") or []]
    default = next((k.this for k in kinds if isinstance(k, exp.DefaultColumnConstraint)), None)
    if isinstance(default, exp.Null):
        default = None
    generated = any(
        isinstance(k, exp.ComputedColumnConstraint | exp.GeneratedAsIdentityColumnConstraint)
        for k in kinds
    )
    serial = node.args["kind"] is not None and node.args["kind"].this in _SERIAL
    yield Fact(
        Kind.ADD_COLUMN,
        text,
        table=table,
        column=column,
        nullable=not any(
            isinstance(k, exp.PrimaryKeyColumnConstraint)
            or (isinstance(k, exp.NotNullColumnConstraint) and not k.args.get("allow_null"))
            for k in kinds
        ),
        has_default=default is not None or generated or serial,
        per_row_value=generated or serial or (default is not None and _is_volatile(default)),
    )
    for kind in kinds:
        constraint = None
        if isinstance(kind, exp.UniqueColumnConstraint | exp.PrimaryKeyColumnConstraint):
            constraint = Constraint.UNIQUE
        elif isinstance(kind, exp.CheckColumnConstraint):
            constraint = Constraint.CHECK
        elif isinstance(kind, exp.Reference) and default is not None:
            # Postgres skips validation when every existing row gets NULL.
            constraint = Constraint.FOREIGN_KEY
        if constraint:
            yield Fact(Kind.ADD_CONSTRAINT, text, table=table, column=column, constraint=constraint)


def _is_volatile(default: exp.Expr) -> bool:
    for node in default.find_all(exp.Func):
        if isinstance(node, exp.Cast | exp.And | exp.Or | exp.Case):
            continue
        name = node.name if isinstance(node, exp.Anonymous) else node.sql_name()
        if name.lower() not in _STABLE_FUNCTIONS:
            return True
    return False
