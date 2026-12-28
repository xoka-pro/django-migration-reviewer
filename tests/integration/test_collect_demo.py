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
        {
            "table": "shop_order",
            "column": "total",
            "old_type": "integer",
            "new_type": "bigint",
            "null_checked": False,
        }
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


ADD_NULLABLE = 'migrations.AddField("order", "note", models.CharField(max_length=9, null=True))'
NOT_NULL = 'models.CheckConstraint(condition=models.Q(note__isnull=False), name="note_not_null")'


@pytest.mark.parametrize(
    ("earlier", "checked"),
    [
        (f'migrations.AddConstraint("order", {NOT_NULL})', True),
        (f'AddConstraintNotValid("order", {NOT_NULL})', False),
        (
            f'AddConstraintNotValid("order", {NOT_NULL}), '
            'ValidateConstraint("order", "note_not_null")',
            True,
        ),
        (
            f'AddConstraintNotValid("order", {NOT_NULL}), '
            "migrations.RunSQL('ALTER TABLE shop_order VALIDATE CONSTRAINT \"note_not_null\"')",
            True,
        ),
        ("", False),
    ],
)
@pytest.mark.parametrize("raw", [True, False])
def test_validated_check_from_an_earlier_release_is_recognised(demo, earlier, checked, raw):
    repo, _ = demo
    header = (
        "from django.contrib.postgres.operations import AddConstraintNotValid, ValidateConstraint\n"
        "from django.db import migrations, models\n"
        "class Migration(migrations.Migration):\n"
        '    dependencies = [("shop", "{}")]\n    operations = [{}]\n'
    )
    write(
        repo,
        "shop/migrations/0007_a.py",
        header.format("0006_customer_email_lower", f"{ADD_NULLABLE}, {earlier}"),
    )
    base = commit(repo)
    change = 'migrations.AlterField("order", "note", models.CharField(max_length=9))'
    if raw:
        change = "migrations.RunSQL('ALTER TABLE shop_order ALTER note SET NOT NULL')"
    write(repo, "shop/migrations/0008_b.py", header.format("0007_a", change))
    code, bundle = collect(repo, base)
    assert code == 0
    (column,) = bundle["migrations"][0]["operations"][0]["columns"]
    assert column["null_checked"] is checked
    assert column["old_type"] == "varchar(9)"


def test_edited_migration_is_not_new(demo):
    repo, _ = demo
    path = repo / "shop/migrations/0001_initial.py"
    path.write_text(path.read_text() + "\n# edited\n")
    _, bundle = collect(repo, "HEAD")
    assert [m["is_new"] for m in bundle["migrations"]] == [False]


def test_check_and_two_step_review_agree(demo, capsys):
    repo, base = demo
    common = ["--base", base, "--project-dir", str(repo)]
    assert main(["check", *common, "--format", "json"]) == 1
    one_step = json.loads(capsys.readouterr().out)
    bundle = repo / "bundle.json"
    assert main(["collect", *common, "--out", str(bundle)]) == 0
    assert main(["review", "--bundle", str(bundle), "--format", "json"]) == 1
    assert json.loads(capsys.readouterr().out) == one_step
    rules = {(f["migration"].split("_")[0], f["rule_id"]) for f in one_step["findings"]}
    assert rules == {
        ("shop.0002", "C002"),
        ("shop.0002", "L001"),
        ("shop.0003", "L001"),
        ("shop.0004", "R001"),
        ("shop.0005", "P001"),
        ("shop.0005", "P002"),
        ("shop.0006", "S001"),
    }


def test_fields_without_a_column(repo):
    """A many-to-many field lives in a table of its own."""
    ignore = shutil.ignore_patterns("__pycache__", "000[2-9]_*")
    shutil.copytree(DEMO, repo, dirs_exist_ok=True, ignore=ignore)
    base = commit(repo)
    write(
        repo,
        "shop/migrations/0002_watchers.py",
        "from django.db import migrations, models\n\n\n"
        "class Migration(migrations.Migration):\n"
        '    dependencies = [("shop", "0001_initial")]\n'
        "    operations = [\n"
        '        migrations.AddField("order", "watchers",\n'
        '            models.ManyToManyField("shop.customer")),\n'
        '        migrations.AlterField("order", "watchers",\n'
        '            models.ManyToManyField("shop.customer", blank=True)),\n'
        "    ]\n",
    )
    code, bundle = collect(repo, base)
    assert code == 0
    added, altered = bundle["migrations"][0]["operations"]
    assert added["sql"][0].startswith("CREATE TABLE")
    assert added["columns"] == altered["columns"] == []
