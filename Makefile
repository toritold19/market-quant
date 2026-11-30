.PHONY: test api web lint

test:
	cd apps/api && .venv/bin/pytest -q
	npm --prefix apps/web test

lint:
	cd apps/api && .venv/bin/ruff check app tests && .venv/bin/mypy
	npm --prefix apps/web run typecheck
	npm --prefix apps/web run lint

api:
	cd apps/api && .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8741 --reload

web:
	npm --prefix apps/web run dev
