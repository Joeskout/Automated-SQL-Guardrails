.PHONY: help app test test-v lint format check hygiene

PYTHON ?= .venv/bin/python
PYTEST ?= .venv/bin/pytest
RUFF ?= .venv/bin/ruff
STREAMLIT ?= .venv/bin/streamlit

help:
	@echo "Targets:"
	@echo "  make app      - Run the Streamlit web app (src/web_app.py)"
	@echo "  make test     - Run the pytest suite quietly"
	@echo "  make test-v   - Run the pytest suite with verbose output"
	@echo "  make lint     - Run Ruff linter checks on src/ and tests/"
	@echo "  make format   - Auto-format src/ and tests/ with Ruff"
	@echo "  make check    - Run lint + pytest (pre-commit / CI gate)"
	@echo "  make hygiene  - Verify working tree cleanliness and no :memory: index entry"

app:
	$(STREAMLIT) run src/web_app.py

test:
	$(PYTHON) -m pytest -q

test-v:
	$(PYTHON) -m pytest -v

lint:
	$(RUFF) check src tests

format:
	$(RUFF) format src tests

check: lint test

hygiene:
	@git status --short
	@test -z "$$(git ls-files | grep -F ':memory:')" || (echo "ERROR: :memory: tracked in git" && exit 1)
	@echo "Repo hygiene OK"
