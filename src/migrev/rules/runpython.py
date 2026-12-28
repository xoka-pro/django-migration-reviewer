"""P001-P004 and S001: what the SQL does not show, read from the migration's source."""

import ast
from collections.abc import Iterator

from migrev.context import Step
from migrev.ddl import Kind
from migrev.model import Severity
from migrev.rules.base import DJANGO, PG, Hit, rule

_DATA_MIGRATIONS = DJANGO + "topics/migrations/#data-migrations"
_OPERATIONS = DJANGO + "ref/migration-operations/"
_MANAGERS = {"objects", "_default_manager", "_base_manager"}
_BATCH_KEYS = ("pk", "id")
_SCHEMA_CHANGES = set(Kind) - {
    Kind.CREATE_TABLE,
    Kind.MODIFY_ROWS,
    Kind.HARMLESS,
    Kind.UNPARSED,
}

type _Function = ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda


def _calls(step: Step, name: str) -> Iterator[ast.Call]:
    for node in ast.walk(ast.parse(step.operation.source)):
        if isinstance(node, ast.Call) and _last_name(node.func) == name:
            yield node


def _last_name(node: ast.expr) -> str:
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def _argument(call: ast.Call, position: int, name: str) -> ast.expr | None:
    if len(call.args) > position:
        return call.args[position]
    return next((k.value for k in call.keywords if k.arg == name), None)


def _is_irreversible(call: ast.Call, name: str) -> bool:
    if any(isinstance(a, ast.Starred) for a in call.args) or any(
        k.arg is None for k in call.keywords
    ):
        return False  # *args or **kwargs: cannot tell
    value = _argument(call, 1, name)
    return value is None or (isinstance(value, ast.Constant) and value.value is None)


@rule("P001", Severity.WARN, _OPERATIONS + "#runpython")
def run_python_without_reverse(step: Step) -> Iterator[Hit]:
    if any(_is_irreversible(call, "reverse_code") for call in _calls(step, "RunPython")):
        yield Hit(
            title="RunPython has no reverse_code",
            impact="Rolling the release back stops here with IrreversibleError.",
            fix="migrations.RunPython(forward, migrations.RunPython.noop)  # or a real reverse",
        )


@rule("S001", Severity.WARN, _OPERATIONS + "#runsql")
def run_sql_without_reverse(step: Step) -> Iterator[Hit]:
    if any(_is_irreversible(call, "reverse_sql") for call in _calls(step, "RunSQL")):
        yield Hit(
            title="RunSQL has no reverse_sql",
            impact="Rolling the release back stops here with IrreversibleError.",
            fix="migrations.RunSQL(sql, reverse_sql=...)  # or migrations.RunSQL.noop",
        )


def _forward_functions(step: Step) -> list[_Function]:
    """The function passed as ``code`` and every local function it reaches."""
    tree = ast.parse(step.operation.source)
    local = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)}
    found: list[_Function] = []
    for call in _calls(step, "RunPython"):
        code = _argument(call, 0, "code")
        queue: list[_Function] = []
        if isinstance(code, ast.Lambda):
            queue.append(code)
        elif isinstance(code, ast.Name) and code.id in local:
            queue.append(local[code.id])
        while queue:
            function = queue.pop()
            if function in found:
                continue
            found.append(function)
            names = {n.id for n in ast.walk(function) if isinstance(n, ast.Name)}
            queue += [local[name] for name in sorted(names & local.keys())]
    return found


class _QuerySets:
    """Recognises queryset expressions, following simple local assignments."""

    def __init__(self, function: _Function) -> None:
        self.assigned = {
            target.id: node.value
            for node in ast.walk(function)
            if isinstance(node, ast.Assign)
            for target in node.targets
            if isinstance(target, ast.Name)
        }

    def chain(self, node: ast.expr, depth: int = 0) -> list[ast.expr] | None:
        """Nodes from the outermost call down to the manager, or None if not a queryset."""
        nodes: list[ast.expr] = []
        current = node
        while True:
            nodes.append(current)
            match current:
                case ast.Attribute(attr=attr) if attr in _MANAGERS:
                    return nodes
                case ast.Attribute(value=value) | ast.Subscript(value=value):
                    current = value
                case ast.Call(func=ast.Attribute() as func):
                    current = func
                case ast.Name(id=name) if name in self.assigned and depth < 5:
                    rest = self.chain(self.assigned[name], depth + 1)
                    return nodes + rest if rest else None
                case _:
                    return None

    def is_unbounded(self, node: ast.expr) -> bool:
        chain = self.chain(node)
        return chain is not None and not any(_limits_rows(n) for n in chain)


def _limits_rows(node: ast.expr) -> bool:
    if isinstance(node, ast.Subscript):
        return True
    if not isinstance(node, ast.Call):
        return False
    method = _last_name(node.func)
    if method in {"filter", "exclude"}:
        keywords = [k.arg or "" for k in node.keywords]
        return any(k in _BATCH_KEYS or k.startswith(("pk__", "id__")) for k in keywords)
    # These return one object or one value, not a set of rows.
    return method in {"get", "first", "last", "count", "exists", "aggregate", "earliest", "latest"}


def _data_problems(function: _Function) -> Iterator[str]:
    querysets = _QuerySets(function)
    for node in ast.walk(function):
        if isinstance(node, ast.For | ast.AsyncFor | ast.comprehension):
            if not querysets.is_unbounded(node.iter):
                continue
            chain = querysets.chain(node.iter) or []
            if not any(_last_name(n) == "iterator" for n in chain):
                yield "loads every row into memory"
            if isinstance(node, ast.For | ast.AsyncFor) and any(
                isinstance(n, ast.Call) and _last_name(n.func) == "save"
                for statement in node.body
                for n in ast.walk(statement)
            ):
                yield "saves rows one by one"
        elif isinstance(node, ast.Call):
            method = _last_name(node.func)
            if (
                method in {"update", "delete"}
                and isinstance(node.func, ast.Attribute)
                and querysets.is_unbounded(node.func.value)
            ):
                yield f"runs one unbatched {method}()"
            elif method in {"list", "tuple", "set"} and isinstance(node.func, ast.Name):
                if node.args and querysets.is_unbounded(node.args[0]):
                    yield "loads every row into memory"


@rule("P002", Severity.WARN, DJANGO + "howto/writing-migrations/#non-atomic-migrations")
def unbatched_data_change(step: Step) -> Iterator[Hit]:
    problems = {p for function in _forward_functions(step) for p in _data_problems(function)}
    if step.operation.kind in {"RunSQL", "SeparateDatabaseAndState"}:
        problems |= {
            f"changes {f.table} in one statement"
            for f in step.existing
            if f.kind is Kind.MODIFY_ROWS and not f.batched
        }
    if problems:
        yield Hit(
            title="Data change is not split into batches: " + ", ".join(sorted(problems)),
            impact="Row locks are held until the transaction ends, and a large table can "
            "exhaust memory or run past the deploy timeout.",
            lock="ROW EXCLUSIVE",
            fix="""\
def forward(apps, schema_editor):
    Model = apps.get_model(app_label, model_name)
    last = 0
    while ids := list(
        Model.objects.filter(pk__gt=last).order_by("pk").values_list("pk", flat=True)[:1000]
    ):
        Model.objects.filter(pk__in=ids).update(...)
        last = ids[-1]

class Migration(migrations.Migration):
    atomic = False""",
        )


def data_with_schema_change(steps: list[Step]) -> Iterator[tuple[Step, Hit]]:
    """P003. Takes the steps of one migration, because the operations live side by side."""
    changed = sorted({f.table for s in steps for f in s.existing if f.kind in _SCHEMA_CHANGES})
    for step in steps:
        if step.migration.atomic and changed and _forward_functions(step):
            yield (
                step,
                Hit(
                    title=f"RunPython shares a transaction with a schema change on {changed[0]}",
                    impact="The lock taken by the schema change is held until the Python code "
                    "finishes.",
                    lock="ACCESS EXCLUSIVE",
                    fix="# Put the RunPython operation in a migration of its own.",
                ),
            )


def _imported_models(tree: ast.Module) -> Iterator[str]:
    """Names bound to a models module or to something imported from one."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            from_models = "models" in module.split(".") and not module.startswith("django.db")
            for alias in node.names:
                is_module = alias.name == "models" and not module.startswith(
                    ("django.db", "django.contrib.gis.db")
                )
                if from_models or is_module:
                    yield alias.asname or alias.name
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.endswith(".models"):
                    yield alias.asname or alias.name.split(".")[0]


def _root_name(node: ast.expr) -> str:
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else ""


@rule("P004", Severity.BLOCK, _DATA_MIGRATIONS)
def direct_model_import(step: Step) -> Iterator[Hit]:
    if not any(_calls(step, "RunPython")):
        return
    tree = ast.parse(step.operation.source)
    imported = set(_imported_models(tree))
    used: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in _MANAGERS:
            used.add(_root_name(node.value))
        elif isinstance(node, ast.Call):
            if _last_name(node.func) == "get_user_model":
                used.add("get_user_model")
                imported.add("get_user_model")
            elif _last_name(node.func)[:1].isupper():
                used.add(_root_name(node.func))
    for name in sorted(used & imported):
        yield Hit(
            title=f"RunPython uses {name} from the current code",
            impact="The class matches the latest code, not the schema at this point in history. "
            "The migration breaks as soon as the model gains a column.",
            fix="Model = apps.get_model(app_label, model_name)  # inside the function",
        )


# Kept next to its implementation above; the engine calls it once per migration.
P003_DOCS = PG + "explicit-locking.html"
