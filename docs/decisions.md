# Decisions

## 1. Two jobs, and a file between them

**Context.** The SQL of a migration comes from Django, and Django imports the project. So the tool
runs code from a pull request, next to an API key and a token that can comment.

**Choice.** `collect` runs that code without secrets. `review` has the secrets and reads only
`bundle.json`, which it treats as hostile: 2 MB limit, strict schema, escaped markdown. The action
uses no cache, because both jobs share one cache scope and `collect` could plant a changed package
in it. If `collect` fails, `review` still runs and turns red: GitHub counts a skipped required
check as passed.

**Price.** A longer workflow. And the author of a pull request can still hide a finding, by writing
a false bundle or editing the workflow. They cannot reach the key.

## 2. Rules decide, the model explains

**Context.** A model reads code well, but its answers vary, and the text it reads can contain
instructions.

**Choice.** Findings, levels and the exit code come from the rules alone. The model gets one call
per migration, has no tools, and its code is shown only if it parses and imports nothing outside
`django.db` and `django.contrib.postgres`. No key, an outage or a spent budget leave a warning and
the templates of the rules.

**Price.** A danger that only the model notices never blocks. It appears under "Additional notes".

## 3. SQL per operation, straight from Django's schema editor

**Context.** `sqlmigrate` prints one text for the whole migration, and Django moves indexes and
foreign keys to its end. Cutting that text would blame the wrong operation.

**Choice.** A small worker repeats the steps of `sqlmigrate` in the project's own interpreter,
keeps each statement with its operation, and records the old and new column types from Django's
state. That is how migrev tells a wider `varchar` from a narrower one. `RunPython` is read as
source and never executed.

**Price.** The worker depends on Django internals and needs a Postgres connection. The benchmark
found one mistake in it: it crashed on many-to-many fields, which have no column.

## 4. Two ways to reach the model

**Context.** The API is billed per token. Many people already pay for a Claude plan.

**Choice.** `--llm api` calls the API. `--llm subscription` starts the `claude` program that the
user installed and signed in to. The default is `off`, because both send code to Anthropic.

- migrev never reads, stores or asks for a Claude login. Anthropic does not let third-party tools
  offer Claude.ai login or route requests through a user's plan on their behalf; it does let people
  run the unmodified program under their own login
  ([Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)).
- It is meant for one person on their own machine. The GitHub Action uses an API key.
- API keys are removed from the program's environment, because they would win over the
  subscription and be billed. It gets no tools and none of the user's settings, memory or servers.

**Price.** The program tells the model the email of the signed-in account, and there is no
documented way to turn that off. An answer that contains it is thrown away, but a disguised copy
would get through. Read a report on an untrusted pull request before posting it.

## 5. Recorded answers

**Context.** Tests, the demo and the benchmark must run without a key, a network or a bill.

**Choice.** Answers are stored under a hash of the model, prompt and schema, and replayed. A change
to any of them makes the old answers unusable instead of quietly wrong. The limit is 16,000 output
tokens because thinking counts towards it: one demo answer took 6,698.

**Price.** Every change of the prompt means recording again.

## 6. A benchmark that can embarrass its author

**Context.** The same author wrote the rules and the open cases.

**Choice.** A separate model run wrote 15 hidden cases before the rules existed. They are reported
as totals only, and the first run is kept in `results/holdout-first-run.json`. In it migrev crashed
on a safe migration, which counts as a false alarm. Generated code is applied to tables with rows,
because a loop over an empty table hides its mistakes.

**Price.** The hidden set works once. After the fix that case is no longer blind, and 15 cases are
too few to tell close results apart.
