# Contributing

You need [uv](https://docs.astral.sh/uv/), and Docker for the integration tests.

```bash
make setup
make check            # lint, types, unit tests; no network
make test-int         # against a real Postgres
make lint-workflows   # actionlint and shellcheck
```

## Adding a rule

1. Add a case to `bench/cases/` with `base.py`, `migration.py` and `expected.yaml`, and a safe case
   that looks similar. `bench/README.md` describes the format.
2. Write the rule in `src/migrev/rules/` with a link to the Postgres or Django documentation.
3. Add one test that it fires and one that it stays silent to `tests/test_rules.py`.

Do not open `bench/holdout/` or `bench/cassettes/` while working on rules, and do not change an
expected answer to make a rule pass. A wrong expected answer is fixed in a commit of its own.

## Changing the prompt

Raise `PROMPT_VERSION` in `src/migrev/advise/run.py`, then record the answers again with
`make cassettes` and `make bench LLM=subscription`.

Commit messages follow [Conventional Commits](https://www.conventionalcommits.org).
