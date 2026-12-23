# Project Status

- **Last updated** — 2026-12-23
- **Current milestone** — M0 · Project Foundation
- **Overall status** — Foundation code and configuration verified in process. Runtime checks are blocked in the current environment. Video upload, indexing, and retrieval are pending.

## Completed

- **M0-01 and M0-02** — Verified package import, the Uvicorn entry point, and the OpenAPI health contract. Both in-process health tests passed.
- **M0-03** — Compose configuration validated and listed PostgreSQL and Qdrant.
- **M0-04** — Established task tracking, decision records, and the changelog.

## Current Work

**M1-01** is IN PROGRESS. The [proposed HTTP contract](README.md#mvp-http-contract-proposed) is documented and awaiting approval under [ADR-006](DECISIONS.md#adr-006--mvp-http-contract). **M0-05** remains open. The previous clean install encountered DNS errors and used an offline fallback with installed packages.

The [database schema](docs/database-schema.md) records the approved frame identity and millisecond storage rules under [ADR-008](DECISIONS.md#adr-008--frame-identity-and-media-timestamps). Same-video constraints and indexing are proposed in ADR-009 and ADR-010. **M1-02** remains TODO pending review and migration verification. The proposed HTTP contract still returns timestamps in seconds.

## Blocked

- **M0-06** — PostgreSQL and Qdrant readiness remain unverified because Docker daemon socket access is denied.
- **M0-07** — The live HTTP smoke test remains unverified because the environment blocks local socket creation.
- **M1-03** — Member 1's upload and validation task is waiting on **M1-01**.

## Next Recommended Task

Review the proposed upload, search, preview, and error conventions in **ADR-006** and record the approval to complete **M1-01**. **M1-03** is the first task for Member 1 once that dependency is complete. See [TASKS.md](TASKS.md) for acceptance criteria.
