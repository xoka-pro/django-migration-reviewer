import json

import pytest

from migrev import cli
from migrev.bundle import MAX_BYTES
from migrev.config import load_config
from migrev.errors import MigrevError

from .factories import bundle, migration, op

BLOCK = op('CREATE INDEX "i" ON "shop_order" ("a")')
WARN = op('ALTER TABLE "shop_order" ADD CONSTRAINT "c" CHECK ("a" > 0)')
INFO = op("TRUNCATE shop_order")
SUPPRESSED = op(*BLOCK["sql"], source="x  # migrev: ignore[L001] reason=small")


@pytest.fixture
def review(tmp_path, capsys):
    def run(*migrations, options=()):
        path = tmp_path / "bundle.json"
        path.write_text(bundle(*migrations).model_dump_json())
        return cli.main(["review", "--bundle", str(path), *options]), capsys.readouterr().out

    return run


@pytest.mark.parametrize(
    ("operation", "options", "code"),
    [
        (None, [], 0),
        (INFO, ["--fail-on", "warn"], 0),
        (SUPPRESSED, [], 0),
        (WARN, [], 0),
        (WARN, ["--fail-on", "warn"], 1),
        (WARN, ["--large-table", "shop_order"], 1),
        (BLOCK, [], 1),
        (BLOCK, ["--disable", "L001"], 0),
    ],
)
def test_exit_code_of_review(review, operation, options, code):
    migrations = [migration(operation)] if operation else []
    assert review(*migrations, options=options)[0] == code


def test_collect_error_beats_findings(review):
    code, output = review(migration(BLOCK), migration(name="0003", error="boom"))
    assert code == 2
    assert "could not be analysed" in output
    assert "L001" in output


@pytest.mark.parametrize("output_format", ["markdown", "json", "github"])
def test_formats(review, output_format):
    code, output = review(migration(BLOCK), options=["--format", output_format])
    assert code == 1
    if output_format == "json":
        assert json.loads(output)["counts"]["block"] == 1
    assert output.startswith("<!-- migrev -->") is (output_format == "github")


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (None, "cannot read the bundle"),
        ("{", "does not match the schema"),
        ("{}", "schema_version: Field required"),
        (" " * (MAX_BYTES + 1), "larger than"),
        (bundle(migration(op("SELECT 1", source="def ("))).model_dump_json(), "does not parse"),
        (bundle().model_dump_json()[:-1] + ', "x": 1}', "x: Extra inputs"),
        (bundle().model_dump_json().replace(":1,", ':"1",'), "schema_version"),
    ],
)
def test_bad_bundle_exits_2(tmp_path, caplog, capsys, content, message):
    path = tmp_path / "bundle.json"
    if content is not None:
        path.write_text(content)
    assert cli.main(["review", "--bundle", str(path)]) == 2
    assert message in caplog.text
    assert capsys.readouterr().out == ""


def test_bad_options_exit_2(review, caplog):
    assert review(options=["--disable", "L999"])[0] == 2
    assert "unknown rules: L999" in caplog.text
    with pytest.raises(SystemExit) as error:
        review(options=["--fail-on", "info"])
    assert error.value.code == 2


def test_crash_exits_2_not_1(review, monkeypatch, caplog):
    monkeypatch.setattr(cli, "analyze", lambda *args: 1 / 0)
    assert review()[0] == 2
    assert "ZeroDivisionError" in caplog.text


@pytest.mark.parametrize(
    ("config", "options", "code"),
    [
        ("", [], 0),
        ('fail_on = "warn"', [], 1),
        ('fail_on = "warn"', ["--fail-on", "block"], 0),
        ('large_tables = ["shop_order"]', [], 1),
        ('fail_on = "warn"\ndisable = ["L005"]', [], 0),
        ('fail_on = "info"', [], 2),
        ('disable = ["nope"]', [], 2),
    ],
)
def test_check_reads_pyproject(tmp_path, monkeypatch, capsys, config, options, code):
    (tmp_path / "pyproject.toml").write_text(f"[tool.migrev]\n{config}\n")
    monkeypatch.setattr(cli, "collect", lambda *args: bundle(migration(WARN)))
    arguments = ["check", "--base", "main", "--project-dir", str(tmp_path), *options]
    assert cli.main(arguments) == code


def test_config_defaults(tmp_path):
    config = load_config(tmp_path)
    assert (config.fail_on, config.postgres_version) == ("block", 17)
    (tmp_path / "pyproject.toml").write_text("not toml")
    with pytest.raises(MigrevError, match="invalid configuration"):
        load_config(tmp_path)
