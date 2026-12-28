# Benchmark cases

`cases/` holds 30 open cases (20 dangerous, 10 safe). `holdout/` holds 15 more
(10 dangerous, 5 safe), written before the rules by a separate LLM agent that
saw the specification and this format, but neither the open cases nor any code.
Do not open `holdout/` while working on rules.

Each case is one migration under review (`migration.py`) on top of a base
(`base.py`). `expected.yaml`:

| Field | Meaning |
|---|---|
| `dangerous` | a reviewer should raise at least one `block` or `warn` finding |
| `rule_ids` | the exact set of rules that should fire |
| `why` | what happens in production, or why nothing does |
| `source` | official documentation that supports `why` |
| `apply_error` | optional: the migration cannot run at all; text Django or Postgres reports |

Rules may fire together only when they describe different problems. In
particular a narrowing type change is `D002` alone, not `D002` and `R001`, and
`L007` accompanies the rules for the heavy operations it counts.

## Running it

- `make bench` compares the tools and writes `results/bench.json`. It needs Docker and replays the
  model's answers from `cassettes/`, so it costs nothing. After a change of the prompt, the model
  or a case, `make bench LLM=subscription` (or `LLM=api`) shows the expected cost and asks for the
  missing answers.
- `make locks` measures write pauses on 5 million rows and writes `results/locks.json` and
  `docs/locks.svg`.

The files in `cassettes/` include answers about holdout cases: do not read them while working on
rules either.
