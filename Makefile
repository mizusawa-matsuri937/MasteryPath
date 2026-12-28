.PHONY: setup web build start dev test check migrate
PY = .venv/bin/python
setup:
	uv sync --frozen
	npm --prefix web ci

web:
	npm --prefix web run dev

build:
	npm --prefix web run build

migrate:
	$(PY) -m server.migrate

start: migrate
	$(PY) -m uvicorn server.main:app --host 127.0.0.1 --port 8000

dev:
	$(PY) -m uvicorn server.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir server --reload-dir learning

check:
	python3 tools/check_public.py
	python3 tools/check.py
	$(PY) -m ruff check server learning contracts tests deploy tools --extend-select E9,F63,F7,F82

test: check
	$(PY) -m pytest -q
	npm --prefix web test
