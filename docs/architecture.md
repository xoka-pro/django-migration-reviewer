# Architecture

The diagram is in the [README](../README.md#how-it-works). This page follows one pull request.

## collect (`src/migrev/collect/`)

1. `discover.py` compares the working tree with the merge base and picks changed Python files.
2. `sql.py` starts `_worker.py` with the project's own interpreter. The environment has no secrets,
   and the connection is read-only by default with timeouts.
3. `_worker.py` loads Django, walks the changed migrations in dependency order and records, for
   each operation, its SQL and column types.
4. `python_ops.py` finds the source of each operation, with its line and the `RunPython` functions.
5. The result is a `Bundle` (`model.py`), written as JSON.

A migration that Django cannot load is kept in the bundle with an error, so it cannot look clean.

## review (`src/migrev/`)

1. `bundle.py` reads the bundle as untrusted input: size, schema, source that must parse.
2. `ddl.py` turns SQL into facts with sqlglot. A statement it does not know becomes an `info`
   finding called `unparsed`.
3. `context.py` tracks what the pull request itself creates: new tables, validated checks, defaults
   that survive.
4. `rules/` holds one function per rule. `engine.py` runs them, applies `disable`, `large_tables`
   and `ignore` comments, and sorts the findings.
5. `advise/` asks a model about each migration with findings, if told to. `client.py` is the only
   file that talks to one; `validate.py` checks the generated code.
6. `report/` writes markdown, JSON or the GitHub comment.

## Around it

- `action.yml` with `scripts/collect.sh` and `scripts/review.sh`: the two halves as an action.
- `bench/`: cases, the comparison of three tools, the check of generated code, the lock measurement.
- `demo/`: a small Django project, its recorded bundle, and answers in `tests/cassettes/`.
