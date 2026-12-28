"""Checks generated code before anyone is asked to copy it."""

import ast

_ALLOWED = ("django.db", "django.contrib.postgres")
# These would make the import list meaningless.
_FORBIDDEN_NAMES = {"__import__", "__builtins__", "eval", "exec", "compile", "open"}


def _allowed(module: str) -> bool:
    return any(module == name or module.startswith(f"{name}.") for name in _ALLOWED)


def problem(code: str) -> str | None:
    """Why the code must not be shown, or None."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return "it is not valid Python"
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = "." * node.level + (node.module or "")
            modules = [base] if _allowed(base) else [f"{base}.{a.name}" for a in node.names]
        elif isinstance(node, ast.Name) and node.id in _FORBIDDEN_NAMES:
            return f"it uses {node.id}"
        else:
            continue
        for module in modules:
            if not _allowed(module):
                return f"it imports {module}"
    return None
