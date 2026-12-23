.DEFAULT_GOAL := dev

PYTHON ?= python3
VENV ?= .venv
API_PORT ?= 8000
DEV_DB ?= video_retrieval_dev
export DEV_DB

.PHONY: dev install postgres db test stop init-dev check-dev-db

dev: postgres
	@"$(VENV)/bin/python" -m video_retrieval.local_dev serve --port "$(API_PORT)"

install:
	@test -x "$(VENV)/bin/python" || "$(PYTHON)" -m venv "$(VENV)"
	"$(VENV)/bin/python" -m pip install -e '.[dev]'

check-dev-db:
	@test "$$DEV_DB" = video_retrieval_dev || { \
		printf '%s\n' 'Local development requires DEV_DB=video_retrieval_dev.' >&2; exit 1; }
	@test "$${POSTGRES_DB-video_retrieval_dev}" = video_retrieval_dev || { \
		printf '%s\n' 'Unset POSTGRES_DB or set it to video_retrieval_dev for local development.' >&2; exit 1; }

postgres: check-dev-db
	@"$(VENV)/bin/python" -m video_retrieval.local_dev postgres

db: postgres
	@"$(VENV)/bin/python" -m video_retrieval.local_dev db

init-dev: postgres
	@"$(VENV)/bin/python" -m video_retrieval.local_dev init

stop: check-dev-db
	@"$(VENV)/bin/python" -m video_retrieval.local_dev stop

test:
	"$(VENV)/bin/python" -m unittest discover -s tests -v
