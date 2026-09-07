# Convenience targets (GNU make / Git Bash). Mirrors CI exactly.
PY ?= .venv/Scripts/python
RUFF ?= .venv/Scripts/ruff
MYPY ?= .venv/Scripts/mypy

.PHONY: install dev lint format typecheck test check migrate

install:
	$(PY) -m pip install -e ".[dev]"

dev:
	$(PY) -m uvicorn app.main:app --reload --port 8000

lint:
	$(RUFF) check app tests alembic && $(RUFF) format --check app tests alembic

format:
	$(RUFF) check --fix app tests alembic && $(RUFF) format app tests alembic

typecheck:
	$(MYPY) app

test:
	$(PY) -m pytest -q --cov=app/services --cov=app/core --cov-report=term-missing

check: lint typecheck test

migrate:
	$(PY) -m alembic upgrade head
