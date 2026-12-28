import json

import pytest

from migrev import cli
from migrev.collect import run, sql
from migrev.config import load_config
from migrev.errors import MigrevError

from .conftest import commit, write

MIGRATION = "class Migration:\n    operations = [\n        A(),\n    ]\n"


@pytest.fixture
def changed(repo):
    write(repo, "a.py")
    base = commit(repo)
    write(repo, "shop/migrations/0002_a.py", MIGRATION)
    return repo, base


def answer(repo, *, error=None, found=True):
    operation = {"kind": "RunSQL", "description": "Raw SQL", "sql": ["SELECT 1;"], "columns": []}
    migration = {
        "app": "shop",
        "name": "0002_a",
        "path": str((repo / "shop/migrations/0002_a.py").resolve()),
        "atomic": True,
        "replaces": False,
        "operations": [] if error else [operation],
        "error": error,
    }
    return {"django_version": "6.1.4", "migrations": [migration] if found else []}


def run_cli(repo, base, monkeypatch, response):
    monkeypatch.setattr(run, "run_worker", lambda *args: response)
    out = repo / "bundle.json"
    code = cli.main(["collect", "--base", base, "--project-dir", str(repo), "--out", str(out)])
    return code, json.loads(out.read_text())


def test_writes_bundle(changed, monkeypatch):
    repo, base = changed
    code, bundle = run_cli(repo, base, monkeypatch, answer(repo))
    assert code == 0
    assert bundle["base_sha"] == base
    assert bundle["migrations"][0]["path"] == "shop/migrations/0002_a.py"
    assert bundle["migrations"][0]["operations"][0]["line"] == 3


def test_failed_migration_is_kept_and_exits_2(changed, monkeypatch):
    repo, base = changed
    code, bundle = run_cli(repo, base, monkeypatch, answer(repo, error="ValueError: boom"))
    assert code == 2
    assert bundle["migrations"][0]["collect_error"] == "ValueError: boom"


def test_migration_unknown_to_django_exits_2(changed, monkeypatch):
    repo, base = changed
    code, bundle = run_cli(repo, base, monkeypatch, answer(repo, found=False))
    assert code == 2
    assert "INSTALLED_APPS" in bundle["migrations"][0]["collect_error"]


def test_tool_error_exits_2(repo, caplog):
    write(repo, "a.py")
    commit(repo)
    assert cli.main(["collect", "--base", "nope", "--project-dir", str(repo)]) == 2
    assert "rev-parse failed" in caplog.text


def test_worker_environment_has_no_secrets_and_is_read_only(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    env = sql._environment()
    assert "ANTHROPIC_API_KEY" not in env
    assert "GITHUB_TOKEN" not in env
    assert "default_transaction_read_only=on" in env["PGOPTIONS"]


def test_missing_interpreter_is_an_error(tmp_path):
    with pytest.raises(MigrevError, match="cannot load the Django project"):
        sql.run_worker(str(tmp_path / "nope"), tmp_path, None, [])


def test_crashed_worker_is_an_error(tmp_path):
    script = tmp_path / "python"
    script.write_text("#!/bin/sh\necho crashed >&2\nexit 3\n")
    script.chmod(0o755)
    with pytest.raises(MigrevError, match="code 3: crashed"):
        sql.run_worker(str(script), tmp_path, None, [])


def test_config(tmp_path):
    assert load_config(tmp_path).settings_module is None
    path = tmp_path / "pyproject.toml"
    path.write_text('[tool.migrev]\nsettings_module = "a.b"\n')
    assert load_config(tmp_path).settings_module == "a.b"
    path.write_text("[tool.migrev]\ntypo = 1\n")
    with pytest.raises(MigrevError, match="invalid configuration"):
        load_config(tmp_path)
