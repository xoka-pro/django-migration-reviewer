<p align="center">
  <img src="docs/icon.png" width="160" alt="migration-reviewer icon">
</p>

<h1 align="center">migration-reviewer</h1>

<p align="center">
  <b>Catches Django migrations that would lock or break production Postgres.</b><br>
  One comment on the pull request: what is dangerous, why, and the safe way to ship it.
</p>

<p align="center">
  <a href="https://github.com/xoka-pro/django-migration-reviewer/actions/workflows/ci.yml"><img src="https://github.com/xoka-pro/django-migration-reviewer/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.12%20%7C%203.13-336791?logo=python&logoColor=white" alt="Python 3.12 | 3.13">
  <img src="https://img.shields.io/badge/Django-6.1-092e20?logo=django&logoColor=white" alt="Django 6.1">
  <img src="https://img.shields.io/badge/Postgres-17-336791?logo=postgresql&logoColor=white" alt="Postgres 17">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-092e20" alt="License: MIT"></a>
</p>

<p align="center">
  <img src="docs/pr-comment.png" width="760" alt="PR comment on a dangerous migration"><br>
  <sub>A comment from a test pull request. GitHub rendered the text; the frame around it is a local page.</sub>
</p>

---

<!-- BENCH:START -->
**On 15 migrations kept hidden while the rules were written, migrev caught 10 of 10 dangerous ones, with 1 false alarm.**

| Hidden set | Precision | Recall | F1 | TP / FP / FN |
|---|---|---|---|---|
| migrev, first run | 0.91 | 1.00 | 0.95 | 10 / 1 / 0 |
| migrev, after the fix | 1.00 | 1.00 | 1.00 | 10 / 0 / 0 |
| django-migration-linter | 0.80 | 0.80 | 0.80 | 8 / 2 / 2 |
| squawk (all rules) | 0.69 | 0.90 | 0.78 | 9 / 4 / 1 |
| squawk (safety rules) | 0.80 | 0.80 | 0.80 | 8 / 2 / 2 |

| Open set (20 dangerous, 10 safe) | Precision | Recall | F1 | TP / FP / FN |
|---|---|---|---|---|
| migrev | 1.00 | 1.00 | 1.00 | 20 / 0 / 0 |
| django-migration-linter | 0.83 | 0.75 | 0.79 | 15 / 3 / 5 |
| squawk (all rules) | 0.65 | 0.85 | 0.74 | 17 / 9 / 3 |
| squawk (safety rules) | 0.83 | 0.75 | 0.79 | 15 / 3 / 5 |

The model's suggested migrations applied cleanly for 30 of 30 dangerous migrations, on tables with 5 rows. An explanation took 12 to 21 s (medians of the two sets) and cost $0.03 to $0.04 per migration at list price.

<sub>2026-12-28, `make bench`, Darwin arm64, 12 CPUs, migrev 0.1.0, python 3.13.12, django 6.1.4, postgres 17.12, django-migration-linter 7.0.0, squawk 2.77.0, claude-sonnet-5-6.</sub>
<!-- BENCH:END -->

The first run crashed on a safe migration with a many-to-many field, which counts as a false alarm.
After the fix that case is no longer blind. [How it compares](#how-it-compares) explains the rows.

## What it catches

This migration looks harmless:

```python
class Migration(migrations.Migration):
    dependencies = [("shop", "0002_order_status_customer")]
    operations = [
        migrations.AddIndex(
            "order", models.Index(fields=["reference"], name="order_reference_idx")
        ),
    ]
```

migrev answers:

> **BLOCK L001** Index on shop_order is built without CONCURRENTLY
> `shop/migrations/0003_order_reference_index.py:7`
>
> Every INSERT, UPDATE and DELETE on the table waits until the build ends. Lock: `SHARE`.

and shows the safe version:

```python
class Migration(migrations.Migration):
    atomic = False
    operations = [AddIndexConcurrently(model_name, index)]
```

| Rule | Finds | Level |
|---|---|---|
| L001 | `CREATE INDEX` without `CONCURRENTLY` | block |
| L002 | `CONCURRENTLY` inside a transaction | block |
| L003 | foreign key added without `NOT VALID` | warn |
| L004 | unique constraint on an existing table | block |
| L005 | `CHECK` added without `NOT VALID` | warn |
| L006 | `SET NOT NULL` on an existing column | block |
| L007 | several slow operations in one transaction | warn |
| R001 | type change that rewrites the table | block |
| R002 | new column with a value computed per row | block |
| D001 | dropped column or table | block |
| D002 | narrower type or `max_length` | block |
| C001 | renamed column or table | block |
| C002 | new `NOT NULL` column with no default in the database | block |
| P001 | `RunPython` without `reverse_code` | warn |
| P002 | data change that is not split into batches | warn |
| P003 | `RunPython` in one transaction with a schema change | warn |
| P004 | model imported from current code in `RunPython` | block |
| S001 | `RunSQL` without `reverse_sql` | warn |

Tables created in the same pull request are left alone, and so are changes that Postgres does
without a rewrite, such as `varchar` to `text`.

## Quickstart

See it on the demo project. No key, database or Docker needed, only
[uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/xoka-pro/django-migration-reviewer
cd django-migration-reviewer
make setup
make demo
```

<p align="center">
  <img src="docs/demo.gif" width="760" alt="make demo in a terminal">
</p>

On your own project, with a Postgres that its settings can reach (an empty one is enough, nothing
is written to it):

```bash
uv tool install git+https://github.com/xoka-pro/django-migration-reviewer
migrev check --base origin/main --python .venv/bin/python --settings config.settings
```

Exit codes: `0` nothing that blocks, `1` blocking findings, `2` the tool could not do its job.

**On pull requests:** copy [docs/workflow.yml](docs/workflow.yml) to `.github/workflows/` and adapt
the `collect` job. The example passes the database as `DATABASE_URL`; if your settings read other
variables, such as `PGHOST`, set those instead. Each pull request gets one comment, updated on every push.

**Explanations by a model** are optional and off by default. They send the migration's code and
SQL to Anthropic.

| `--llm` | Uses |
|---|---|
| `off` | the rules' own templates |
| `api` | the Claude API, with `ANTHROPIC_API_KEY`; billed per token |
| `subscription` | the `claude` program you installed and signed in to; counts against your plan's limits. For your own use on your own machine, see [docs/decisions.md](docs/decisions.md) |
| `replay` | recorded answers |

`MAX_COST_USD` (default 5) stops a run from asking further.

## Why two jobs

Django can only produce a migration's SQL by importing the project, so `collect` runs code from the
pull request; it gets no secrets and read-only access. `review` holds the API key and may comment,
but it only reads the bundle that `collect` wrote and never checks out the pull request. A pull
request from a fork is judged by the rules alone, and the report goes to the job summary.

## How it compares

A migration counts as flagged when at least one rule of the tool fires.
[bench/mapping.yaml](bench/mapping.yaml) lists the rules of the other tools that do not count;
"safety rules" leaves out the Squawk rules about style and session settings, which fire on almost
every Django migration.

- **[django-migration-linter](https://github.com/3YOURMIND/django-migration-linter)** also supports
  MySQL and SQLite, and warns about `DROP INDEX`, which migrev does not.
  It reads SQL without the old column type, so it cannot tell a wider `varchar` from a narrower one.
- **[Squawk](https://squawkhq.com)** checks any SQL file, not only Django's, needs no database, and
  has many more rules. It does not see `RunPython`, which is a comment in the output of
  `sqlmigrate`.
- **migrev** knows the state of Django's models and reads `RunPython` code, but supports only
  Django on Postgres and has to import the project.

## How it works

```mermaid
flowchart LR
    PR[Pull request] --> D[git diff]
    D --> S[SQL from Django]
    D --> A[RunPython source]
    S --> B[bundle.json]
    A --> B
    B --> V[Schema check]
    V --> R[Rules]
    R --> M[Model explains]
    R --> C[Comment and status]
    M --> C
```

Rules decide, the model explains: its answer cannot remove a finding or change its level. Generated
code is shown only if it parses and imports nothing but `django.db` and
`django.contrib.postgres`. More in [docs/architecture.md](docs/architecture.md).

## What a lock looks like

![Longest write: naive migration vs suggested way](docs/locks.svg)

<!-- LOCKS:START -->
Longest single write on a table of 5 million rows, while 4 connections keep writing. Median of 3 runs (lowest to highest).

| Change | Naive migration | Suggested way |
|---|---|---|
| Add an index (L001) | 4.1 s (4.1 s to 4.4 s) | 120 ms (104 ms to 135 ms) |
| Make a column NOT NULL (L006) | 349 ms (348 ms to 350 ms) | 2 ms (2 ms to 3 ms) |
| Change integer to bigint (R001) | 2.8 s (2.6 s to 4.0 s) | 828 ms (162 ms to 1.0 s) |

<sub>2026-12-28, `make locks`, Darwin arm64, 12 CPUs, Postgres in Docker with default settings, PostgreSQL 17.12.</sub>
<!-- LOCKS:END -->

## Configuration

```toml
[tool.migrev]
settings_module = "config.settings"
postgres_version = 17
fail_on = "block"               # or "warn"
disable = ["S001"]
large_tables = ["shop_order"]   # every warning on these blocks
model = "claude-sonnet-5-6"
```

The action takes the same options as inputs, because `review` does not read files from the pull
request. To accept one finding, give the reason next to the operation:

```python
operations = [
    migrations.RemoveField("order", "note"),  # migrev: ignore[D001] reason=unused since release 1
]
```

## Limitations

- **The benchmark is small and not neutral.** Language models wrote the cases and the expected
  answers, and the open cases come from the author of the rules. Read the hidden set, not the open
  one, and expect worse on real projects.
- **"Applied cleanly" is a low bar.** The suggested migrations ran on small tables with clean data.
  That does not show they are the best plan, or that they survive dirty data.
- **Dropping a column is always flagged,** even in the second release, when it is safe. It needs an
  `ignore` comment.
- **Table size is unknown.** An index on ten rows blocks like one on ten million.
- **P002 is a guess** made from the source of `RunPython`. It misses loops hidden in helper modules.
- **The author of a pull request can hide a finding,** by editing the workflow or the bundle. The
  tool helps honest authors; it does not replace review.
- **`--llm api` is tested only against a stand-in server.** The published numbers come from
  `--llm subscription`.

## Reproduce the numbers

```bash
make bench    # three tools and the model's advice, replayed from bench/cassettes; needs Docker
make locks    # write pauses, takes several minutes; needs Docker
make readme   # puts results/*.json into this file
```
