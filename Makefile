.PHONY: setup check test-int lint-workflows demo cassettes bench locks readme

setup:
	uv sync

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy
	uv run python scripts/readme.py --check
	uv run pytest --cov

test-int:
	uv run pytest -m integration

ACTIONLINT = docker run --rm -v "$(CURDIR):/repo" -w /repo
ACTIONLINT_IMAGE = rhysd/actionlint:1.7.12@sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667

lint-workflows:
	$(ACTIONLINT) $(ACTIONLINT_IMAGE) .github/workflows/ci.yml docs/workflow.yml
	$(ACTIONLINT) --entrypoint shellcheck $(ACTIONLINT_IMAGE) scripts/collect.sh scripts/review.sh scripts/demo_repo.sh

# Recorded answers: needs no key, no database and no network. Exit code 1 means findings.
demo:
	uv run migrev review --bundle demo/bundle.json --llm replay --cassettes tests/cassettes || [ $$? -eq 1 ]

# Records the answers for the demo again, with your own Claude subscription.
cassettes:
	rm -f tests/cassettes/*.json
	uv run migrev review --bundle demo/bundle.json --llm subscription --cassettes tests/cassettes || [ $$? -eq 1 ]

# Compares three tools and writes results/bench.json. Needs Docker. Uses the recorded answers in
# bench/cassettes; LLM=subscription or LLM=api asks for missing ones after showing the cost.
LLM = replay
bench:
	uv run --group bench python -m bench.run --llm $(LLM) $(if $(YES),--yes)

# Write pauses on 5 million rows: results/locks.json and docs/locks.svg. Takes several minutes.
locks:
	uv run --group bench python -m bench.locks

readme:
	uv run python scripts/readme.py
