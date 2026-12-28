from collections.abc import Iterator

import pytest
from testcontainers.community.postgres import PostgresContainer


@pytest.fixture(scope="session")
def postgres() -> Iterator[dict[str, str]]:
    with PostgresContainer("postgres:17", username="migrev", password="migrev") as container:
        yield {
            "PGHOST": container.get_container_host_ip(),
            "PGPORT": str(container.get_exposed_port(5432)),
            "PGUSER": "migrev",
            "PGPASSWORD": "migrev",
            "PGDATABASE": container.dbname,
        }


@pytest.fixture(autouse=True)
def pg_env(postgres: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in postgres.items():
        monkeypatch.setenv(name, value)
