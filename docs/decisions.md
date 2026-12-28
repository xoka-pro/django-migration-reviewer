# Decisions

## Two ways to reach the model

`--llm api` uses the Claude API and is billed per token. `--llm subscription` starts the `claude`
program that the user installed and signed in to, so the call counts against their own plan.

- The default is `off`: code and SQL leave the machine only when someone asks for it.
- migrev never reads, stores or asks for a Claude login. Anthropic does not let third-party
  tools offer Claude.ai login or route requests through a user's plan on their behalf; it does
  let people run the unmodified program under their own login. See
  [Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance).
- It is meant for one person on their own machine. The GitHub Action uses an API key.
- API keys and cloud settings are removed from the program's environment, because they would
  win over the subscription and be billed. A login without a subscription is refused.
- The prompt holds text from a pull request, so the program gets no tools, an empty working
  directory, and none of the user's settings, hooks, memory or MCP servers.
- The program still tells the model the email of the signed-in account, and there is no documented
  way to turn that off. An answer that contains the email is thrown away. A disguised copy would
  get through, so read a report on an untrusted pull request before posting it anywhere.
- `cost_usd` is then the list price of the same tokens, not a charge. `MAX_COST_USD` still
  applies, to protect the limits of the plan.

## 16,000 output tokens per answer

Thinking counts towards `max_tokens`. One demo answer took 6,698 tokens
(`tests/cassettes/`), so a limit of 2,048 would have cut it short.

## A failed explanation is not an error

No key, no subscription, an outage or an exhausted budget produce a warning and the templates of
the rules. The exit code depends on the rules alone.

## Recorded answers are keyed by model, prompt and schema

`make demo` and the tests replay `tests/cassettes/`. `demo/bundle.json` is `migrev collect` run on
the repository that `scripts/demo_repo.sh` makes from `demo/`.

## The action caches nothing

Both jobs of a pull request share one cache scope. Code from the pull request runs in `collect`
and could put a changed package there, which `review` would then run next to the API key.

## What the two jobs do not protect against

The author of a pull request controls the bundle. They cannot reach the key or the token, but
they can hide a finding: by writing a false bundle from code that `collect` imports, or by editing
the workflow itself. The report helps honest authors; it does not replace reading the code.

## A review that cannot run is red

If `collect` fails, `review` still runs, replaces the old comment with "could not be analysed" and
exits with 2. GitHub treats a skipped required check as passed, so `review` needs
`if: ${{ !cancelled() }}`.

## How the benchmark stays honest

- The unit is one migration: dangerous or not. `bench/mapping.yaml` says which rules of the other
  tools do not count, and why. Squawk is shown with all its default rules and without the ones
  about style and session settings.
- The holdout was written before the rules, by a separate model run, and is reported as totals
  only. Its first run is kept in `results/holdout-first-run.json`: migrev crashed on one safe
  migration (a many-to-many field has no column). The crash counts as a false alarm there. The
  fix came afterwards, so later holdout numbers are no longer blind for that case.
- Generated code is applied to a database with a few rows in every table, because a loop over an
  empty table hides its mistakes. "Ran" means that it applied, not that it was the best advice.
