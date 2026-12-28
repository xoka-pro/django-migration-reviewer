"""Cut a migration file into one source fragment per operation.

A fragment holds everything a rule needs to judge the operation without the
rest of the file: the comment above it, the call itself and, when the call
refers to module-level functions, those functions and the imports.
"""

import ast
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Fragment:
    line: int
    source: str


def _operations_node(tree: ast.Module) -> ast.expr | None:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "Migration":
            for item in node.body:
                match item:
                    case ast.Assign(targets=[ast.Name(id="operations")], value=value):
                        return value
                    case ast.AnnAssign(target=ast.Name(id="operations"), value=value):
                        return value
    return None


def _names(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _start_line(node: ast.stmt) -> int:
    decorators = getattr(node, "decorator_list", [])
    return min([node.lineno, *(d.lineno for d in decorators)])


def _call_source(text: str, lines: list[str], node: ast.expr) -> str:
    """The call with its comments, unindented so that the result parses on its own."""
    above: list[str] = []
    line = node.lineno - 1
    while line > 0 and lines[line - 1].lstrip().startswith("#"):
        above.insert(0, lines[line - 1].strip())
        line -= 1
    call = ast.get_source_segment(text, node) or ""
    last = lines[(node.end_lineno or node.lineno) - 1].encode()
    trailing = last[node.end_col_offset :].decode().lstrip(" ,)]")
    if trailing.startswith("#"):
        call += f"  {trailing}"
    return "\n".join([*above, call])


def split_operations(text: str, count: int) -> list[Fragment]:
    """Return ``count`` fragments, one per operation Django loaded.

    When the list is built dynamically the elements cannot be matched, and
    every operation gets the whole file: imprecise, but nothing is hidden.
    """
    tree = ast.parse(text)
    lines = text.splitlines()
    node = _operations_node(tree)
    if (
        not isinstance(node, ast.List)
        or len(node.elts) != count
        or any(isinstance(e, ast.Starred) for e in node.elts)
    ):
        return [Fragment(line=node.lineno if node else 1, source=text)] * count

    definitions = {
        n.name: n for n in tree.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
    }
    imports = [n for n in tree.body if isinstance(n, ast.Import | ast.ImportFrom)]

    fragments = []
    for element in node.elts:
        used: set[str] = set()
        queue = [element]
        while queue:
            for name in sorted(_names(queue.pop()) & definitions.keys() - used):
                used.add(name)
                queue.append(definitions[name])  # type: ignore[arg-type]
        parts: list[ast.stmt] = [*imports, *(definitions[n] for n in used)] if used else []
        spans = sorted((_start_line(p), p.end_lineno or p.lineno) for p in parts)
        source = "\n".join(
            [
                *("\n".join(lines[a - 1 : b]) for a, b in spans),
                _call_source(text, lines, element),
            ]
        )
        fragments.append(Fragment(line=element.lineno, source=source))
    return fragments
