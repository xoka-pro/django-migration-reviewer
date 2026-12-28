import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from migrev.cli import main

from ..conftest import commit, write

pytestmark = pytest.mark.integration
DEMO = Path(__file__).parents[2] / "demo"


@pytest.fixture
def demo(repo):
    """The demo project with every migration after 0001 added in a pull request."""
    ignore = shutil.ignore_patterns("__pycache__")
    shutil.copytree(DEMO, repo, dirs_exist_ok=True, ignore=ignore)
    later = [p for p in (repo / "shop/migrations").glob("0*.py") if p.stem != "0001_initial"]
    texts = {p: p.read_text() for p in later}
    for path in later:
        path.unlink()
    base = commit(repo)
    for path, text in texts.items():
        path.write_text(text)
    commit(repo)
    return repo, base


def collect(repo, base):
    out = repo / "bundle.json"
    out.unlink(missing_ok=True)
    code = main(["collect", "--base", base, "--project-dir", str(repo), "--out", str(out)])
    return code, json.loads(out.read_text()) if out.exists() else None


def test_bundle_for_five_kinds_of_migration(demo):
    code, bundle = collect(*demo)
    assert code == 0
    kinds = {m["name"]: [o["kind"] for o in m["operations"]] for m in bundle["migrations"]}
    assert kinds == {
        "0002_order_status_customer": ["AddField", "AddField"],
        "0003_order_reference_index": ["AddIndex"],
        "0004_order_total_bigint": ["AlterField"],
        "0005_backfill_status": ["RunPython"],
        "0006_customer_email_lower": ["AddIndexConcurrently", "RunSQL"],
    }
    by_name = {m["name"]: m for m in bundle["migrations"]}
    status, customer = by_name["0002_order_status_customer"]["operations"]
    assert "DROP DEFAULT" in status["sql"][1]
    # The index is deferred by Django and must still belong to its own operation.
    assert any(s.startswith("CREATE INDEX") for s in customer["sql"])
    assert by_name["0004_order_total_bigint"]["operations"][0]["columns"] == [
        {"table": "shop_order", "column": "total", "old_type": "integer", "new_type": "bigint"}
    ]
    assert "for order in" in by_name["0005_backfill_status"]["operations"][0]["source"]
    assert by_name["0006_customer_email_lower"]["atomic"] is False


def test_statements_match_sqlmigrate(demo):
    repo, base = demo
    _, bundle = collect(repo, base)
    for migration in bundle["migrations"]:
        output = subprocess.run(
            [sys.executable, "manage.py", "sqlmigrate", "shop", migration["name"]],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        expected = [
            line
            for line in output.splitlines()
            if not line.startswith("--") and line not in {"BEGIN;", "COMMIT;"}
        ]
        assert sorted(s for o in migration["operations"] for s in o["sql"]) == sorted(expected)


def test_concurrent_index_in_atomic_migration_is_still_collected(demo):
    repo, base = demo
    path = repo / "shop/migrations/0006_customer_email_lower.py"
    path.write_text(path.read_text().replace("    atomic = False\n", ""))
    code, bundle = collect(repo, base)
    assert code == 0
    assert bundle["migrations"][-1]["atomic"] is True
    assert "CONCURRENTLY" in bundle["migrations"][-1]["operations"][0]["sql"][0]


def test_nested_run_python_is_never_executed(demo):
    repo, base = demo
    write(
        repo,
        "shop/migrations/0007_nested.py",
        """\
from pathlib import Path
from django.db import migrations

def forward(apps, schema_editor):
    Path("executed").touch()

class Migration(migrations.Migration):
    dependencies = [("shop", "0006_customer_email_lower")]
    operations = [
        migrations.SeparateDatabaseAndState(database_operations=[migrations.RunPython(forward)])
    ]
""",
    )
    code, _ = collect(repo, base)
    assert code == 0
    assert not (repo / "executed").exists()


def test_project_code_cannot_write_to_the_database(demo, caplog):
    repo, base = demo
    path = repo / "shop/migrations/0005_backfill_status.py"
    path.write_text(
        path.read_text()
        + "\nfrom django.db import connection\n"
        + "connection.cursor().execute('CREATE TABLE written (id int)')\n"
    )
    assert collect(repo, base) == (2, None)
    assert "read-only transaction" in caplog.text


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("import missing_package\n", "No module named 'missing_package'"),
        ("raise SystemExit(0)\n", "SystemExit"),
        ("DATABASES = {}\nINSTALLED_APPS = ['shop']\n", "PostgreSQL"),
    ],
)
def test_broken_settings_exit_2_with_a_clear_message(demo, caplog, text, message):
    repo, base = demo
    write(repo, "config/settings.py", text)
    assert collect(repo, base) == (2, None)
    assert message in caplog.text
