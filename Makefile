.PHONY: setup check test-int demo cassettes

setup:
	uv sync

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy
	uv run pytest --cov

test-int:
	uv run pytest -m integration

# Recorded answers: needs no key, no database and no network. Exit code 1 means findings.
demo:
	uv run migrev review --bundle demo/bundle.json --llm replay --cassettes tests/cassettes || [ $$? -eq 1 ]

# Records the answers for the demo again, with your own Claude subscription.
cassettes:
	rm -f tests/cassettes/*.json
	uv run migrev review --bundle demo/bundle.json --llm subscription --cassettes tests/cassettes || [ $$? -eq 1 ]
