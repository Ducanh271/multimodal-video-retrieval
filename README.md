# Natural Language Video Retrieval

The goal is to find relevant moments in videos using queries such as “Find a person wearing a red shirt near a motorcycle.” The MVP will return a video UUID, a timestamp in seconds, and a preview frame for each match. This foundation provides the FastAPI entry point, an API liveness check, and local PostgreSQL and Qdrant configuration. Upload, indexing, and search are planned.

## Architecture

The API runs as a modular monolith. It will handle ingestion and retrieval in one Python application, with PostgreSQL for structured metadata and Qdrant for similarity search.

- **Indexing** — Upload → validate → read metadata with FFprobe → sample frames at fixed intervals with FFmpeg and OpenCV → embed sampled images with OpenCLIP → store metadata in PostgreSQL and vectors in Qdrant.
- **Retrieval** — Normalize the query → embed it with the matching OpenCLIP text encoder → retrieve Qdrant candidates → validate candidates against PostgreSQL → return valid matches in similarity order.
- **Storage** — Keep original videos as the source of truth and save previews under the local `data/` directory. Use UUIDs to link records and vectors. Record the embedding model name and checkpoint version, and make repeat indexing reuse frame and vector records where practical.

Start with one CPU model and bounded frame batches. Load the model only when indexing or retrieval needs it. Richer query understanding and reranking can be added once similarity search works.

## Project layout

```text
src/video_retrieval/main.py  FastAPI app and GET /health
tests/test_health.py        In-process HTTP tests
pyproject.toml              Python package and dependencies
compose.yaml                PostgreSQL and Qdrant
.env.example                Local Compose configuration template
```

## Development on Fedora

Use Python 3.12 or newer with `venv` and `pip`. The commands below use Fedora's default `python3`. Use an explicit interpreter if your default is older. Docker with the Compose plugin is needed for the optional databases. FFmpeg, OpenCV, OpenCLIP, and database clients can be added when their features land.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m unittest discover -s tests -v
python -m uvicorn video_retrieval.main:app --reload
```

In another terminal, run `curl --fail http://127.0.0.1:8000/health`. Expect `{"status":"ok"}`. The endpoint checks API liveness and requires no databases or model files. Uvicorn provides access and error logs. Set `UVICORN_LOG_LEVEL` in the shell to change verbosity. Interactive API docs are at `http://127.0.0.1:8000/docs`.

## Local databases

Copy the environment template once and set a local `POSTGRES_PASSWORD` in `.env` before running Compose.

```bash
cp .env.example .env
# Edit .env and set POSTGRES_PASSWORD before continuing.
docker compose config --quiet
docker compose up -d
docker compose ps
curl --fail http://127.0.0.1:6333/readyz
```

PostgreSQL and Qdrant listen on loopback ports 5432 and 6333 by default. If you change `QDRANT_PORT`, use that port for the readiness check. Compose uses named volumes, and `docker compose down` stops the services while preserving their data. PostgreSQL reads its initialization credentials when the data volume is first created. Use `.env` for local credentials and keep it out of version control. [Docker Compose environment variables](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation), [PostgreSQL image](https://hub.docker.com/_/postgres), [Qdrant monitoring](https://qdrant.tech/documentation/guides/monitoring/)
