# Override with: make install-backend UV_INDEX=https://pypi.org/simple
# Backend port for dev mode; change when 8000 is taken: make backend PORT=8100 side by side with make frontend PORT=8100
UV_INDEX ?= https://pypi.tuna.tsinghua.edu.cn/simple
PORT ?= 8000
export UV_DEFAULT_INDEX := $(UV_INDEX)

.PHONY: backend frontend install-backend install-frontend test typecheck build check deploy deploy-down

backend:
	uv run --project backend uvicorn workbench.main:app --reload --host 127.0.0.1 --port $(PORT)

frontend:
	VITE_API_TARGET=http://127.0.0.1:$(PORT) npm --prefix frontend run dev -- --host 127.0.0.1 --port 5173

install-backend:
	uv sync --project backend --extra dev

install-frontend:
	npm --prefix frontend install

test:
	uv run --project backend --extra dev pytest backend/tests -q --basetemp=backend/.pytest_tmp

typecheck:
	npm --prefix frontend run typecheck

build:
	npm --prefix frontend run build

check: test typecheck build

deploy:
	./scripts/deploy.sh

deploy-down:
	./scripts/deploy.sh --down