# Natural Language Video Retrieval

The goal is to find relevant moments in videos using queries such as “Find a person wearing a red shirt near a motorcycle.” The MVP will return a video UUID, a timestamp in seconds, and a preview frame for each match. The application provides a liveness check and an MP4 upload endpoint verified with live PostgreSQL. Indexing and search are planned.

## Architecture

The API runs as a modular monolith. It will handle ingestion and retrieval in one Python application, with PostgreSQL for structured metadata and Qdrant for similarity search.

- **Indexing** — Upload → validate → read metadata with FFprobe → sample frames at fixed intervals with FFmpeg and OpenCV → embed sampled images with OpenCLIP → store metadata in PostgreSQL and vectors in Qdrant.
- **Retrieval** — Normalize the query → embed it with the matching OpenCLIP text encoder → retrieve Qdrant candidates → validate candidates against PostgreSQL → return valid matches in similarity order.
- **Storage** — Keep original videos as the source of truth and save previews under the local `data/` directory. Use UUIDs to link records and vectors. Record the embedding model name and checkpoint version, and make repeat indexing reuse frame and vector records where practical.

Start with one CPU model and bounded frame batches. Load the model only when indexing or retrieval needs it. Richer query understanding and reranking can be added once similarity search works.

See the [database schema](docs/database-schema.md) for the migration 0001 tables, future-phase ERD, and recording-time semantics.

## MVP API behavior

- **Upload** — Accept a video for validation. Save a valid upload unchanged on the local filesystem under a video UUID. Reject invalid uploads without leaving partial files.
- **Search** — Accept a natural-language query, normalize whitespace, and reject empty queries. Return matches in similarity order. Each match includes a video UUID, a timestamp in seconds, and a usable reference to a preview frame. A valid query can return no matches.

### MVP HTTP contract (PROPOSED)

The HTTP details below are pending approval under [ADR-006](DECISIONS.md#adr-006--mvp-http-contract).

#### Upload video

`POST /videos` takes `multipart/form-data` with one required binary part named `file`. There are no other request fields. After validation and storage of the original, the API returns `201 Created` with `application/json`.

```json
{"video_id":"550e8400-e29b-41d4-a716-446655440000"}
```

A malformed multipart body returns `400`, an unsupported request content type returns `415`, and a missing or repeated `file` part or a file that fails video validation returns `422`.

After confirming the upload row, the API probes the saved original before responding. A metadata probe or database update failure still returns `201` with the same response shape and preserves the original.

#### Search videos

`POST /search` takes `application/json` with one required string field, `query`. A query that is empty after whitespace normalization returns `422`.

```json
{"query":"Find a person wearing a red shirt near a motorcycle"}
```

The API returns `200 OK` with `application/json`. The `results` array is in descending similarity order and is empty when no matches qualify.

```json
{
  "results": [
    {
      "video_id": "550e8400-e29b-41d4-a716-446655440000",
      "timestamp_seconds": 12.5,
      "preview_url": "/videos/550e8400-e29b-41d4-a716-446655440000/frames/550e8400-e29b-41d4-a716-446655440001/preview"
    }
  ]
}
```

Video and frame UUIDs in responses use lowercase hyphenated strings. The timestamp is a nonnegative JSON number measured in seconds from the start of the original video. Malformed JSON returns `400`, an unsupported request content type returns `415`, and a missing, non-string, or blank query returns `422`.

#### Fetch a preview

`preview_url` is a path relative to the API origin. Clients request it with `GET /videos/{video_id}/frames/{frame_id}/preview`. The frame UUID identifies the sampled frame, and the video UUID must match the frame's parent video and the search result's `video_id`. A successful response is `200 OK` with the image bytes and their image media type. Invalid UUID syntax returns `422`. A missing preview or a frame that does not belong to the requested video returns `404`.

#### Error responses

The three endpoints return errors as `application/json` with an `error` object containing a string `code` for clients and a string `message` for people.

| HTTP status | Error code | When returned |
| --- | --- | --- |
| `400 Bad Request` | `malformed_request` | The multipart or JSON body cannot be parsed. |
| `404 Not Found` | `preview_not_found` | No preview is available for the requested video and frame pair. |
| `415 Unsupported Media Type` | `unsupported_media_type` | The request content type does not match the endpoint. |
| `422 Unprocessable Content` | `validation_error` | The parsed input fails endpoint validation. |
| `500 Internal Server Error` | `internal_error` | An unexpected server failure. The message is generic. |

```json
{"error":{"code":"validation_error","message":"The query must not be blank."}}
```

## Project layout

```text
src/video_retrieval/main.py  FastAPI app and GET /health
tests/test_health.py        In-process HTTP tests
pyproject.toml              Python package and dependencies
compose.yaml                PostgreSQL and Qdrant
.env.example                Local Compose configuration template
```

## Development on Fedora

Use Python 3.12 or newer with `venv` and `pip`. The commands below use Fedora's default `python3`. Use an explicit interpreter if your default is older. Docker with the Compose plugin is needed for the optional databases. Upload validation and metadata extraction require `ffprobe` on PATH. The upload tests use `ffmpeg` to generate small video fixtures and use test doubles for PostgreSQL. OpenCV and OpenCLIP can be added when their features land.

Clone the repository and run the following from its root. On first setup, copy `.env.dev.example` to `.env.dev`, restrict access to the file, and set two new, distinct passwords. Docker Compose reads this file for the separate development project. The existing `.env` continues to configure the original PostgreSQL and Qdrant services.

```bash
test -e .env.dev || cp .env.dev.example .env.dev
chmod 600 .env.dev
# Set DEV_POSTGRES_BOOTSTRAP_PASSWORD and DEV_POSTGRES_RUNTIME_PASSWORD in .env.dev.
make install
make postgres
make init-dev
make dev
```

`make postgres` starts only `postgres-dev` in the `video-retrieval-dev` Compose project. It publishes PostgreSQL on `127.0.0.1:5433` and uses the `video-retrieval-dev-pgdata` volume. `make init-dev` uses `video_retrieval_dev_admin` to prepare `video_retrieval_dev`, apply migration 0001 when needed, and set up the restricted `video_retrieval_dev_app` role. Repeat setup preserves the existing data and passwords. Use the same passwords for an existing volume.

`make dev` checks the schema and uses the runtime role before starting Uvicorn at `127.0.0.1:8000` with reload. It saves uploads under `data/dev-videos`. The runtime role can read and insert video rows, update only `duration`, `resolution`, `fps`, and `status`, and read the migration ledger.

### Grant metadata permissions on an existing development volume

Fresh `make init-dev` provisioning applies the column grants. On an existing development volume, run this once as the bootstrap admin before starting the updated API. Enter the development bootstrap password at the prompt.

```bash
make postgres
docker compose --project-name video-retrieval-dev --env-file .env.dev -f compose.dev.yaml \
  exec postgres-dev psql -X -h 127.0.0.1 -W -U video_retrieval_dev_admin \
  -d video_retrieval_dev --single-transaction --set=ON_ERROR_STOP=1 \
  -c "DO \$\$ BEGIN IF current_database() <> 'video_retrieval_dev' OR current_user <> 'video_retrieval_dev_admin' THEN RAISE EXCEPTION 'Unexpected development database or role'; END IF; END \$\$;" \
  -c 'GRANT UPDATE (duration, resolution, fps, status) ON public.videos TO video_retrieval_dev_app'
make init-dev
```

Repeat initialization audits the grants. The grant applies only to the dedicated development instance.

### Run video uploads locally

Open [Swagger UI](http://127.0.0.1:8000/docs) and use **POST /videos** → **Try it out** to upload an MP4, or use curl.

- Originals are saved under `data/dev-videos/<video_id>.mp4`, and the database stores the path relative to `data/dev-videos`.
- `VIDEO_UPLOAD_MAX_BYTES` defaults to `104857600` (100 MiB) when omitted. Startup rejects values that are not positive integers. Upload accepts only MP4 and checks the actual container and a bounded initial frame sample with `ffprobe`.
- A second FFprobe pass reads metadata from the first video stream, skipping cover art, and has an eight-second timeout. `metadata_ready` means all three fields committed. `metadata_failed` means the probe failed and the failure status committed. `uploaded` can persist after an interruption or a rolled-back metadata write. The API reconciles an uncertain metadata commit by reading the status for the UUID.
- If the initial upload insert commit is uncertain, the application checks for the video UUID. If it still cannot confirm the outcome, it keeps the original and logs the UUID for reconciliation. Use that UUID to compare the original with the PostgreSQL record once the database is available.

```bash
curl --fail-with-body -F 'file=@example.mp4' http://127.0.0.1:8000/videos
```

In another terminal, run `make db` to open `psql` on `video_retrieval_dev` and compare the returned UUID with PostgreSQL:

```sql
SELECT id, filename, status, duration, resolution, fps, storage_path, uploaded_at
FROM public.videos ORDER BY uploaded_at DESC LIMIT 10;
```

Use `\q` to exit and run `make test` for the in-process unit tests. These tests use database doubles and run independently of PostgreSQL. `GET /health` returning `{"status":"ok"}` confirms API liveness. Use the development startup check or PostgreSQL to verify the schema. Stop the API with Ctrl+C and PostgreSQL with `make stop`, which preserves the container's volume.

Run `RUN_METADATA_POSTGRES_TESTS=1 make test` to include the M1-04 integration tests. They use Docker Compose to start a disposable development PostgreSQL instance with its own volume and loopback port, and use temporary storage for uploads.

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

### Apply and roll back migration 0001 on a test database

Create a separate empty database for migration verification. These commands target `video_retrieval_migration_test`.

```bash
docker compose exec -T postgres sh -c \
  'exec createdb -U "$POSTGRES_USER" video_retrieval_migration_test'
docker compose exec -T postgres sh -c \
  'exec psql -X -U "$POSTGRES_USER" -d video_retrieval_migration_test --single-transaction --set=ON_ERROR_STOP=1 -f -' \
  < migrations/0001_mvp_schema.up.sql
```

The up script creates three business tables and records version 1 in the same transaction. Rerunning it with version 1 already recorded returns an error. With the application role, verify that `to_regclass('videos') = to_regclass('public.videos')`.

Rollback deletes the three business tables and their rows. Run it on the disposable test database when version 1 is the latest applied migration.

```bash
docker compose exec -T postgres sh -c \
  'exec psql -X -U "$POSTGRES_USER" -d video_retrieval_migration_test --single-transaction --set=ON_ERROR_STOP=1 -f -' \
  < migrations/0001_mvp_schema.down.sql
```

The down script removes the version 1 record and preserves `public.schema_migrations`. Rerun the up command to verify reapplication.

The M1-04 integration tests use the disposable development workflow above.
