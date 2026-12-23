# Repository Guidelines

## Layout and Scope

Keep the project a CPU-friendly modular monolith. `src/video_retrieval/main.py` exposes the FastAPI app and `GET /health`. Put tests under `tests/`. Add modules when they implement working behavior. `compose.yaml` manages PostgreSQL and Qdrant for local development.

## Development and Testing

Use Python 3.12 or newer on Fedora. In a virtual environment, run `python -m pip install -e '.[dev]'` to install the project and test dependencies. Start the API with `python -m uvicorn video_retrieval.main:app --reload`.

Run `python -m unittest discover -s tests -v` after code changes. Put tests in `test_*.py`. The health tests exercise HTTP behavior in process without a network listener, database, or model. Use small, redistributable fixtures for future video tests.

Copy `.env.example` to `.env`, set a local PostgreSQL password, and run `docker compose config --quiet` after Compose changes. Run `docker compose up -d` when testing database integration.

## Implementation Conventions

Use four spaces for indentation, `snake_case` for modules and functions, and `PascalCase` for classes. Type public functions and use Pydantic for API schemas. Read settings from the environment and keep credentials out of source code and logs.

Use UUIDs to link PostgreSQL metadata and Qdrant vectors. Keep originals as the source of truth and store videos and previews on the filesystem. Record the OpenCLIP model name and checkpoint version alongside indexed data. Make repeated indexing converge on the same records where practical. Keep frame batches bounded and defer model loading until required.

## Changes and Reviews

Keep the README and this guide aligned with the implementation. Use short, imperative commit subjects such as `Add video metadata loader`. In pull requests, summarize the change, list the checks you ran, and link the relevant issue when available.

## Project Tracking

- Always read [TASKS.md](TASKS.md) and [PROJECT_STATUS.md](PROJECT_STATUS.md) before starting a task.
- Work only on the explicitly requested task and check its dependencies before implementation.
- Update `TASKS.md` when a task is completed or blocked. Record blockers and their reasons.
- Mark a task DONE only when its acceptance criteria and relevant tests pass. Never mark unrelated tasks complete.
- Never change task ownership without agreement.
- Update `PROJECT_STATUS.md` after meaningful progress and [CHANGELOG.md](CHANGELOG.md) for significant changes.
- Record accepted architectural decisions in [DECISIONS.md](DECISIONS.md).
- Keep all progress documentation concise and accurate.
