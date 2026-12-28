.PHONY: setup check test-int

setup:
	uv sync

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy
	uv run pytest --cov

test-int:
	uv run pytest -m integration
