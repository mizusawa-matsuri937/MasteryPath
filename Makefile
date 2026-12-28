.PHONY: setup web build start dev test check migrate test-node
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
	$(PY) tools/serve.py --llm off

dev:
	MP_REMOTE_ENABLED=0 MP_LLM_BASE_URL= MP_LLM_MODEL= MP_EMBED_BASE_URL= MP_EMBED_MODEL= MP_OCR_PROVIDER=tesseract $(PY) -m uvicorn server.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir server --reload-dir learning

check:
	python3 tools/check_public.py
	python3 tools/check.py
	$(PY) -m ruff check server learning contracts tests deploy tools --extend-select E9,F63,F7,F82

test-node:
	node --test --test-concurrency=1 tests/mini/*.test.mjs tests/performance/client/*.test.mjs

test: check test-node
	$(PY) -m pytest -q
	npm --prefix web test
