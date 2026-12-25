# Changelog

Entries are ordered from earliest to latest.

## 2026-12-23 — Project foundation

- **Reported changes** — Initialized the FastAPI application, Python package, health tests, README, contributor guide, environment template, and Compose configuration for PostgreSQL and Qdrant.
- **Reported verification** — The initial foundation work reported an offline editable install, two passing health tests, and successful Compose configuration validation. A clean install encountered DNS errors. Live service and HTTP checks did not complete.

## 2026-12-23 — Project tracking

- **Documentation changes** — Added milestone tasks, a status dashboard, architecture decisions, and this changelog. Appended the tracking workflow to the contributor guide.
- **Independently verified** — Inspected the current files and reran both in-process health tests successfully in the existing environment. Uvicorn loaded the application, OpenAPI exposed the health route, and Compose validated and listed both services.
- **Runtime verification pending** — Docker daemon access and local socket creation were denied. Database readiness and live API liveness remain unverified. The clean dependency install was not repeated during this documentation task.

## 2026-12-23 — MVP API contract review

- Consolidated the agreed upload and search behavior in the README and recorded the missing HTTP contract details in project tracking.
- Kept M1-01 at TODO pending those details. M1-03 still depends on M1-01.

## 2026-12-23 — Proposed MVP HTTP contract

- Documented upload, search, preview access, and error responses in the README and recorded the proposal in ADR-006.
- Moved M1-01 to IN PROGRESS pending approval. M1-03 remains queued behind it.

## 2026-12-23 — Proposed database schema

- Documented the seven-table baseline ERD, field meanings, storage boundaries, timestamp semantics, and open questions.
- Added proposed ADR-007 for real-world recording time. M1-02 remains TODO, and M1-01 still awaits HTTP contract approval.

## 2026-12-23 — MVP schema review

- Recorded the approved nullable segment reference, frame UUID as the Qdrant point ID, millisecond media offsets, frame uniqueness, and one embedding model/version per collection in ADR-008.
- Documented PostgreSQL columns and indexes and proposed same-video foreign keys, indexing retries, and versioned configuration in ADR-009 and ADR-010. The proposed HTTP response still uses seconds. M1-01 and M1-02 remain open.

## 2026-12-23 — MP4 video upload

- Implemented MP4 upload with a configurable 100 MiB default limit, FFprobe validation, UUID-based local storage, and a separate PostgreSQL metadata writer.
- Verified upload, validation, and file cleanup with database doubles. An uncertain commit triggers a UUID lookup and keeps the original for reconciliation if the result remains unknown.

## 2026-12-23 — MVP database migration 0001

- Added transactional up/down scripts for videos, segments, and frames. Rollback preserves the migration ledger.
- Accepted ADR-007 and the MVP frame-to-segment portion of ADR-009.

## 2026-12-23 — PostgreSQL migration verification

- Verified migration 0001 up → down → up on `video_retrieval_migration_test`. Catalog, data integrity, version guards, search path, and ledger preservation checks passed. Rolled back test records and confirmed the final version is 1 with empty business tables. Completed M1-02.

## 2026-12-23 — PostgreSQL upload verification

- Verified successful upload, invalid and malformed input, size limits, rejected writes, and commit reconciliation on `video_retrieval_migration_test`. Fixed cleanup after PostgreSQL explicitly rejects a commit with SQLSTATE `40001`. All 16 unit tests passed. A separate live PostgreSQL run passed 10 integration scenarios, including cleanup. The integration runner was used outside the repository. Completed M1-03.

## 2026-12-24 — Dedicated development PostgreSQL instance

- Added a separate Compose project, volume and credentials for development. The API and `make db` use a restricted runtime role. Development Make targets report sanitized Compose failures, and the API validates the upload limit at startup.

## 2026-12-25 — Video metadata extraction

- Added a post-upload FFprobe pass for duration, resolution, and average FPS. Persisted metadata and readiness in one update. A post-upload failure preserves the original and the upload response.
- Added column-level UPDATE grants for the development runtime role. Verified metadata persistence, original-file integrity, privilege boundaries, and rollback and uncertain-commit handling. All 65 tests passed, including three on disposable development PostgreSQL.
