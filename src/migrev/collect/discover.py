"""Find Python files that changed since the base commit."""

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from migrev.errors import MigrevError

_MIGRATION_PATH = re.compile(r"(^|/)migrations/\d{4}_\w+\.py$")


@dataclass(frozen=True, slots=True)
class Changes:
    root: Path
    base_sha: str
    head_sha: str
    paths: list[str]  # relative to root
    added: frozenset[str]


def looks_like_migration(path: str) -> bool:
    return _MIGRATION_PATH.search(path) is not None


def _git(cwd: Path, *args: str) -> str:
    try:
        result = subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise MigrevError(f"cannot run git: {exc}") from exc
    if result.returncode != 0:
        raise MigrevError(f"git {args[0]} failed: {result.stderr.strip()}")
    return result.stdout


def changed_python_files(project_dir: Path, base: str) -> Changes:
    """Added or modified files, including uncommitted ones.

    The working tree is compared rather than HEAD because the working tree is
    what Django will import.
    """
    root = Path(_git(project_dir, "rev-parse", "--show-toplevel").strip()).resolve()
    commit = _git(root, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}").strip()
    try:
        base_sha = _git(root, "merge-base", commit, "HEAD").strip()
    except MigrevError as exc:
        raise MigrevError(
            f"no common ancestor with {base!r}; in CI check out with fetch-depth: 0"
        ) from exc
    # --no-renames turns a renamed migration into an added one: it is new to the database.
    diff = ("diff", "--name-only", "-z", "--no-renames")
    added = _git(root, *diff, "--diff-filter=A", base_sha)
    modified = _git(root, *diff, "--diff-filter=MT", base_sha)
    untracked = _git(root, "ls-files", "-z", "--others", "--exclude-standard")
    paths = {p for p in (added + modified + untracked).split("\0") if p.endswith(".py")}
    return Changes(
        root=root,
        base_sha=base_sha,
        head_sha=_git(root, "rev-parse", "HEAD").strip(),
        paths=sorted(paths),
        added=frozenset((added + untracked).split("\0")),
    )
