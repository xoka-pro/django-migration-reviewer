import pytest

from migrev.collect.discover import changed_python_files, looks_like_migration
from migrev.errors import MigrevError

from .conftest import commit, git, write


def test_reports_committed_modified_and_untracked_files(repo):
    write(repo, "app/migrations/0001_initial.py")
    write(repo, "gone.py")
    write(repo, "same.py")
    base = commit(repo)
    write(repo, "app/migrations/0002_new.py")
    (repo / "gone.py").unlink()
    commit(repo)
    write(repo, "app/migrations/0001_initial.py", "x = 2\n")
    write(repo, "app/migrations/0003_untracked.py")
    write(repo, "notes.txt")

    changes = changed_python_files(repo, base)

    assert changes.base_sha == base
    assert changes.paths == [
        "app/migrations/0001_initial.py",
        "app/migrations/0002_new.py",
        "app/migrations/0003_untracked.py",
    ]


def test_ignores_files_that_only_changed_on_the_base_branch(repo):
    write(repo, "a.py")
    commit(repo)
    git(repo, "checkout", "-qb", "feature")
    write(repo, "mine.py")
    commit(repo)
    git(repo, "checkout", "-q", "main")
    write(repo, "theirs.py")
    commit(repo)
    git(repo, "checkout", "-q", "feature")

    assert changed_python_files(repo, "main").paths == ["mine.py"]


def test_renamed_migration_counts_as_new(repo):
    write(repo, "app/migrations/0002_a.py")
    base = commit(repo)
    git(repo, "mv", "app/migrations/0002_a.py", "app/migrations/0003_a.py")
    commit(repo)
    assert changed_python_files(repo, base).paths == ["app/migrations/0003_a.py"]


def test_unknown_base_is_an_error(repo):
    write(repo, "a.py")
    commit(repo)
    with pytest.raises(MigrevError, match="rev-parse failed"):
        changed_python_files(repo, "nope")


def test_unrelated_history_suggests_fetch_depth(repo):
    write(repo, "a.py")
    commit(repo)
    git(repo, "checkout", "-q", "--orphan", "other")
    commit(repo, "unrelated")
    with pytest.raises(MigrevError, match="fetch-depth: 0"):
        changed_python_files(repo, "main")


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("shop/migrations/0002_x.py", True),
        ("migrations/0002_x.py", True),
        ("shop/migrations/__init__.py", False),
        ("shop/models.py", False),
        ("shop/oldmigrations/0002_x.py", False),
    ],
)
def test_looks_like_migration(path, expected):
    assert looks_like_migration(path) is expected
