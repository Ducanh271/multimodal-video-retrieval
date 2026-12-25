# Project Tasks

M0–M4 are the MVP milestones. Dependencies indicate which tasks must finish before implementation or verification can proceed. The dashboard in [PROJECT_STATUS.md](PROJECT_STATUS.md) summarizes the current milestone.

## M0 — Project Foundation

| Task ID | Description | Owner | Status | Dependencies | Acceptance criteria |
| --- | --- | --- | --- | --- | --- |
| M0-01 | Establish Python package and local development instructions | Shared | DONE | None | Package imports in the existing Fedora environment. README documents setup, tests, and the API command. |
| M0-02 | Implement and test API liveness | Shared | DONE | M0-01 | Uvicorn loads the entry point, OpenAPI includes `GET /health`, and in-process tests verify GET 200 with `{"status":"ok"}` and POST 405. |
| M0-03 | Configure local PostgreSQL and Qdrant | Shared | DONE | None | Compose validates with a supplied password and lists exactly the two services. Config provides persistent volumes, loopback bindings, and a credential-free environment template. |
| M0-04 | Establish project tracking | Shared | DONE | M0-01, M0-02, M0-03 | Tasks, dashboard, decisions, and changelog agree with repository evidence. IDs and dependencies validate, and AGENTS.md documents the tracking workflow. |
| M0-05 | Verify a clean dependency install | Shared | TODO | M0-01 | A fresh virtual environment with package index access installs `.[dev]` and passes the health tests. The previous attempt hit DNS errors and the fallback reused installed packages. |

**Local development isolation** — `make init-dev` provisions `video_retrieval_dev` on a separate Compose instance. Verified repeat setup, runtime privileges, upload and fixture cleanup, sanitized Compose diagnostics, startup limit validation, and 27 unit tests. The original PostgreSQL instance stayed in place.

**Development guard follow-up** — Verified that development rejects other PostgreSQL endpoints before connecting, and that startup and repeat initialization reject unexpected effective runtime privileges. All 43 unit tests passed. Privilege drift scenarios ran on a disposable PostgreSQL instance.

## M1 — Video Ingestion

| Task ID | Description | Owner | Status | Dependencies | Acceptance criteria |
| --- | --- | --- | --- | --- | --- |
| M1-01 | Define the MVP API and data contracts | Shared | IN PROGRESS | M0-04 | Document upload and search interfaces, UUIDs, timestamps in seconds, preview references, and expected error responses. |
| M1-02 | Define the database schema and migration path | Shared | DONE | M0-06, M1-01 | On an empty PostgreSQL test database, verify up → down → up, the catalog and integrity checks for the three MVP tables, duplicate sample rejection, version guards, and the application role's search path. Verify that down preserves the migration ledger. |
| M1-03 | Implement upload and validation | Member 1 | DONE | M1-01 | A valid MP4 returns 201 with its UUID after file storage and metadata commit. Invalid uploads and definite database failures leave no file or row. Uncertain commits are reconciled by UUID. Unit and live PostgreSQL tests pass. |
| M1-04 | Extract and persist video metadata | Member 1 | DONE | M1-02, M1-03 | FFprobe extracts duration, dimensions, and FPS from a known fixture. PostgreSQL stores them against the video UUID, and probe and persistence failures preserve the original. |

**M1-01 progress** — The [README HTTP contract](README.md#mvp-http-contract-proposed) covers upload, search, preview access, and errors. [ADR-006](DECISIONS.md#adr-006--mvp-http-contract) records the proposal. M1-01 is awaiting approval, and M1-03 is waiting on M1-01.

**M1-02 complete** — Verified migration 0001 up → down → up on `video_retrieval_migration_test` as the application role. The [MVP schema](docs/database-schema.md), integrity checks, version guards, search path, and ledger preservation passed. Test records were rolled back. The test database is at version 1 with empty business tables.

**M1-03 complete** — Verified MP4 upload over the in-process HTTP interface using PostgreSQL over TCP on `video_retrieval_migration_test`. Successful upload, input rejection, database failure, and commit reconciliation passed. All 16 unit tests passed. A separate live PostgreSQL run passed 10 integration scenarios, including cleanup. Test rows and files were removed.

**M1-04 complete** — Verified duration, resolution, and FPS on a generated MP4. All 65 tests passed, including three disposable PostgreSQL tests for persisted metadata, rollback, uncertain commit, and restricted runtime grants. [ADR-012](DECISIONS.md#adr-012--post-upload-video-metadata)

## M2 — Frame Processing and Visual Indexing

| Task ID | Description | Owner | Status | Dependencies | Acceptance criteria |
| --- | --- | --- | --- | --- | --- |
| M2-01 | Sample and save preview frames | Member 1 | TODO | M1-04 | A fixture yields previews on disk at a configurable fixed interval. Recorded timestamps match the fixture within a documented tolerance. |
| M2-02 | Generate OpenCLIP image embeddings | Member 1 | TODO | M2-01 | CPU inference processes bounded batches and returns vectors of the expected dimension. The model name and checkpoint version are recorded. |
| M2-03 | Persist frame metadata in PostgreSQL | Member 1 | TODO | M1-02, M2-01, M2-02 | Store the video UUID, millisecond offset, preview reference, sampling method, and sampling version with each frame UUID. Repeating the same sampling run preserves each frame UUID under the agreed unique key. |
| M2-04 | Upsert frame vectors into Qdrant | Member 1 | TODO | M0-06, M2-02, M2-03 | Point IDs equal frame UUIDs. Each collection uses one embedding model and version. Repeating an upsert leaves the expected point count. |

## M3 — Basic Natural Language Retrieval

| Task ID | Description | Owner | Status | Dependencies | Acceptance criteria |
| --- | --- | --- | --- | --- | --- |
| M3-01 | Validate and normalize search queries | Member 2 | TODO | M1-01 | Whitespace is normalized, empty queries are rejected, and meaningful query terms are preserved. |
| M3-02 | Generate OpenCLIP text embeddings | Member 2 | TODO | M2-02, M3-01 | Text embeddings use the image model's checkpoint and vector dimension. CPU inference succeeds for a representative query. |
| M3-03 | Retrieve similar vectors from Qdrant | Member 2 | TODO | M2-04, M3-02 | A limited similarity query returns frame UUIDs and scores from the matching collection. An empty index returns no matches. |
| M3-04 | Validate and filter candidate metadata | Member 2 | TODO | M2-03, M3-03 | PostgreSQL resolves candidate UUIDs to video IDs, timestamps, and preview references. Stale or missing records are excluded. |
| M3-05 | Order candidates by similarity | Member 2 | TODO | M3-04 | Valid candidates are ordered by descending similarity. Tests cover order and result limits. |
| M3-06 | Expose the search API | Member 2 | TODO | M1-01, M3-05 | The API returns video UUIDs, timestamps, and usable preview references. Tests cover a match, no results, and invalid input. |

## M4 — Integration and Evaluation

| Task ID | Description | Owner | Status | Dependencies | Acceptance criteria |
| --- | --- | --- | --- | --- | --- |
| M4-01 | Verify the upload-to-search workflow | Shared | TODO | M0-07, M1-04, M2-04, M3-06 | A fixture can be uploaded, indexed, and found by query using live services. A returned preview opens and its timestamp matches the source. |
| M4-02 | Assemble a small evaluation dataset | Shared | TODO | M1-01 | Document redistributable video fixtures, representative natural-language queries, and expected timestamp ranges. |
| M4-03 | Measure and document the CPU baseline | Shared | TODO | M4-01, M4-02 | Record retrieval relevance, latency, and peak memory with the fixture set, model version, and hardware details so results can be reproduced. |

## Blocked Foundation Tasks

| Task ID | Description | Owner | Status | Dependencies | Acceptance criteria | Reason |
| --- | --- | --- | --- | --- | --- | --- |
| M0-06 | Verify PostgreSQL and Qdrant at runtime | Shared | BLOCKED | M0-03 | Start both Compose services, confirm PostgreSQL readiness and Qdrant `/readyz`, and record the results. | This environment denies Docker daemon socket access. Compose configuration was verified without starting services. |
| M0-07 | Run a live HTTP liveness smoke test | Shared | BLOCKED | M0-02 | Start Uvicorn and confirm `curl` receives HTTP 200 and the expected JSON from `/health` over loopback. | This environment blocks local socket creation. In-process health tests pass. |

## Future Scope (Outside MVP)

| Task ID | Description | Owner | Status | Dependencies | Acceptance criteria |
| --- | --- | --- | --- | --- | --- |
| F-01 | Evaluate object detection | Member 1 | TODO | M4-03 | Compare detection outputs and CPU cost on a labeled subset of the evaluation data. |
| F-02 | Evaluate tracking | Member 1 | TODO | F-01 | Measure whether track IDs remain consistent across frames for annotated examples. |
| F-03 | Evaluate action recognition | Member 1 | TODO | M4-03 | Compare action labels against annotated clips and report CPU cost. |
| F-04 | Evaluate temporal reasoning | Member 2 | TODO | M4-03 | Evaluate ordered-event queries against labeled sequences and report accuracy. |
| F-05 | Evaluate hybrid retrieval | Member 2 | TODO | M4-03 | Compare hybrid search with the vector baseline on the same queries and report relevance and latency. |
| F-06 | Evaluate MinIO for media storage | Shared | TODO | M4-01 | Document integration and migration trade-offs and verify upload and preview access in a prototype. |
