# Project Status

- **Last updated** — 2026-12-25
- **Current milestone** — M1 · Video Ingestion
- **Overall status** — Foundation code and configuration verified in process. MP4 upload passed PostgreSQL integration tests over TCP. Indexing and retrieval are pending.

## Completed

- **M0-01 and M0-02** — Verified package import, the Uvicorn entry point, and the OpenAPI health contract. Both in-process health tests passed.
- **M0-03** — Compose configuration validated and listed PostgreSQL and Qdrant.
- **M0-04** — Established task tracking, decision records, and the changelog.
- **M1-02** — Verified migration 0001 up → down → up, schema and integrity checks, version guards, ledger preservation, and the application role's search path on `video_retrieval_migration_test`. The test database is at version 1 with empty business tables.
- **M1-03** — Verified committed upload metadata, the saved original, rejected requests, database failure cleanup, and UUID reconciliation after commit errors on `video_retrieval_migration_test`. All 16 unit tests passed. A separate live PostgreSQL run passed 10 integration scenarios, including removal of the test rows and files.
- **M1-04** — Verified extraction and atomic persistence of duration, resolution, and FPS. All 65 tests passed, including three on disposable development PostgreSQL. Existing development volumes need the [column-level grant](README.md#grant-metadata-permissions-on-an-existing-development-volume).

## Current Work

Use `make init-dev` for first-time database setup, `make dev` to start the local upload API, and `make db` to inspect `video_retrieval_dev` on the separate PostgreSQL instance at loopback port 5433. Verified restricted runtime privileges, developer upload and fixture cleanup, and all 27 unit tests. Migration and integration checks on the original instance remain separate.

Development startup now validates the PostgreSQL endpoint and audits effective runtime privileges. Repeat initialization reports privilege drift without updating grants. All 43 unit tests passed.

**M1-01** is IN PROGRESS. The [proposed HTTP contract](README.md#mvp-http-contract-proposed) is documented and awaiting approval under [ADR-006](DECISIONS.md#adr-006--mvp-http-contract). **M0-05** remains open. The previous clean install encountered DNS errors and used an offline fallback with installed packages.

## Blocked

- **M0-06** — PostgreSQL and Qdrant readiness remain unverified because Docker daemon socket access is denied.
- **M0-07** — The live HTTP smoke test remains unverified because the environment blocks local socket creation.

## Next Recommended Task

Review the proposed upload, search, preview, and error conventions in **ADR-006** and record the approval to complete **M1-01**. **M1-03** is the first task for Member 1 once that dependency is complete. See [TASKS.md](TASKS.md) for acceptance criteria.
