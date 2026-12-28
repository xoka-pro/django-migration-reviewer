import subprocess
import sys
import uuid

import psycopg
import pytest
from psycopg import sql

from bench.project import load_cases, write_base, write_change

pytestmark = pytest.mark.integration


@pytest.fixture
def database(postgres, monkeypatch):
    name = f"case_{uuid.uuid4().hex}"
    with psycopg.connect(
        host=postgres["PGHOST"],
        port=postgres["PGPORT"],
        user=postgres["PGUSER"],
        password=postgres["PGPASSWORD"],
        dbname=postgres["PGDATABASE"],
        autocommit=True,
        application_name="migrev-tests",
        options="-c statement_timeout=30s -c lock_timeout=5s "
        "-c idle_in_transaction_session_timeout=60s",
    ) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        monkeypatch.setenv("PGDATABASE", name)
        yield
        connection.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


def migrate(project):
    return subprocess.run(
        [sys.executable, "manage.py", "migrate", "--verbosity=0"],
        cwd=project,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("case", load_cases(), ids=lambda c: c.id)
def test_case_applies_to_an_empty_database(case, database, tmp_path):
    write_base(case, tmp_path)
    base = migrate(tmp_path)
    assert base.returncode == 0, base.stderr
    write_change(case, tmp_path)
    change = migrate(tmp_path)
    if error := case.expected.get("apply_error"):
        assert change.returncode != 0
        assert error in change.stderr
    else:
        assert change.returncode == 0, change.stderr
