# Architecture Decisions

These records reflect the [README](README.md) and explicit project requirements. Accepted decisions describe the intended architecture, including components that are still pending.

## ADR-001 — Modular monolith with FastAPI

- **Status** — Accepted
- **Context** — The MVP needs ingestion and retrieval on a resource-conscious Fedora development setup.
- **Decision** — Use one FastAPI application with internal module boundaries. Run the API on the host and use Compose for PostgreSQL and Qdrant.
- **Reason** — This keeps deployment and local development simple while allowing ingestion and retrieval to evolve independently within the codebase.
- **Consequences** — Both workflows share one application and can add modules as features are implemented.

## ADR-002 — Metadata and vector storage

- **Status** — Accepted
- **Context** — Retrieval needs similarity search and structured video and frame relationships.
- **Decision** — Store metadata in PostgreSQL and embeddings in Qdrant. Link records with UUIDs and validate search candidates against PostgreSQL.
- **Reason** — Each store handles the workload it was selected for.
- **Consequences** — Indexing must preserve stable record identities across both stores. Retrieval must handle stale candidates.

## ADR-003 — Local media storage

- **Status** — Accepted
- **Context** — The application needs original video files and preview images.
- **Decision** — Store media on the local filesystem and use originals as the source of truth. Keep MinIO outside the MVP.
- **Reason** — Local storage keeps the MVP's infrastructure and setup small.
- **Consequences** — Metadata stores reference media files. Derived previews can be regenerated from originals.

## ADR-004 — CPU-first visual indexing

- **Status** — Accepted
- **Context** — Indexing should bound CPU and memory requirements and support retries.
- **Decision** — Probe video metadata with FFprobe, sample frames at fixed intervals with FFmpeg and OpenCV, and use one OpenCLIP checkpoint for image and text embeddings. Record the model name and checkpoint version.
- **Reason** — Fixed intervals and bounded batches limit processing costs, and the shared checkpoint keeps image and text vectors compatible.
- **Consequences** — Load the model when needed and reuse records on repeat indexing where practical. A checkpoint change requires compatible vectors for both indexing and search.

## ADR-005 — Similarity-based MVP retrieval

- **Status** — Accepted
- **Context** — The first search version needs to return timestamped visual matches.
- **Decision** — Normalize the query, embed it, retrieve candidates from Qdrant, validate metadata in PostgreSQL, and return results in similarity order.
- **Reason** — This establishes a measurable baseline using the MVP's visual embeddings.
- **Consequences** — Results provide a video UUID, timestamp, and preview. Temporal reasoning, hybrid retrieval, and advanced reranking can be evaluated after the baseline.

## ADR-006 — MVP HTTP contract

- **Status** — PROPOSED
- **Context** — M1-01 needs an HTTP contract for the agreed upload and retrieval behavior before implementation can start.
- **Decision** — Propose `POST /videos` with one multipart `file` and a `201` response containing `video_id`. Propose `POST /search` with a JSON `query` and a `200` response containing a `results` array. Each result has `video_id`, `timestamp_seconds`, and `preview_url`. Use lowercase hyphenated UUIDs and numeric seconds from the start of the video. Fetch previews through the returned relative path with `GET /videos/{video_id}/frames/{frame_id}/preview`. Use one JSON error envelope and the status mappings in the [README contract](README.md#mvp-http-contract-proposed).
- **Reason** — These interfaces expose the existing MVP behavior with one upload field, one query field, and a preview path resolved by video and frame identity.
- **Consequences** — If approved, ingestion and retrieval will share the documented wire formats. Preview access resolves the IDs to a locally stored image. M1-01 remains open until agreement is recorded.

## ADR-007 — Real-world recording time

- **Status** — ACCEPTED
- **Context** — Media offsets locate content within a video. Recording start and system receipt are separate real-world timestamps, and recording metadata may be missing or unreliable.
- **Decision** — Add nullable `recorded_at` (`TIMESTAMPTZ`), `recorded_at_source` (`TEXT`), and `recorded_at_confidence` (`NUMERIC`) to `videos`. Set `uploaded_at` to `TIMESTAMPTZ NOT NULL` for system receipt. Upload time must never substitute for recording time. Confidence has a CHECK for 0 to 1 inclusive and stays NULL when unknown or unassessed. Suggested source strings are `camera_metadata`, `container_metadata`, `user_provided`, `inferred`, and `unknown`. The source enum remains undecided.
- **Reason** — Separating these timestamps preserves the distinction between when a video was recorded and when the system received it.
- **Consequences** — Consumers must account for missing or unreliable recording time. ADR-008 defines the storage unit for media offsets. See the [proposed schema](docs/database-schema.md#timestamp-semantics).

## ADR-008 — Frame identity and media timestamps

- **Status** — ACCEPTED
- **Context** — Fixed-interval frame indexing can precede segment creation, and repeat indexing needs a stable frame identity across PostgreSQL and Qdrant.
- **Decision** — Keep segments and allow `frames.segment_id` to be NULL. Use the frame UUID (`frames.id`) as the Qdrant point ID and omit `embedding_id`. Store video-relative timestamps as `BIGINT` milliseconds, using `timestamp_ms` for frames and millisecond start and end fields for intervals. Enforce `UNIQUE (video_id, timestamp_ms, sampling_method, sampling_version)` on frames. Each MVP Qdrant collection holds embeddings for one model and version.
- **Reason** — Frames can be indexed before segmentation. The composite uniqueness rule identifies a sample across retries, and the frame UUID links its metadata and vector directly.
- **Consequences** — The PostgreSQL storage unit changes to milliseconds. The existing proposed HTTP response in ADR-006 still exposes numeric `timestamp_seconds` and converts from stored milliseconds at the API boundary.

## ADR-009 — Same-video relational integrity

- **Status** — PARTIALLY ACCEPTED
- **Context** — A foreign key to a single parent UUID can confirm a referenced row exists while permitting a frame, observation, or relationship to point across videos.
- **Accepted for MVP** — Use `frames(segment_id, video_id)` → `segments(id, video_id)` with `MATCH SIMPLE` and a parent `UNIQUE (id, video_id)`. The frame-to-video FK still applies when the frame has no segment. The video and segment FKs in migration 0001 use `ON DELETE NO ACTION` and `ON UPDATE NO ACTION`.
- **Proposed for future phases** — Observations would share a `video_id` across the frame and object instance FKs, and relationships would share a `video_id` across both endpoint FKs. The resulting same-video rules and corresponding composite keys for the future tables remain proposed.
- **Reason** — Sharing the video key lets PostgreSQL enforce the intended source timeline.
- **Consequences** — The [schema](docs/database-schema.md#constraints-and-indexes) lists the MVP constraints and the future proposals. Migration 0001 creates no object or relationship tables.

## ADR-010 — Indexing retries and versioned configuration

- **Status** — PROPOSED
- **Context** — Indexing writes to PostgreSQL, Qdrant, and the filesystem, so an interrupted attempt may leave partial outputs.
- **Decision** — Track `uploaded`, `indexing`, `indexed`, and `failed` on the video. Run inside the monolith without a message queue. Retry with the same sampling profile and collection, preserving the frame UUID with a PostgreSQL upsert on the approved frame key and upserting the vector with that UUID. Record the method and sampling version per frame and maintain sampling parameters and the collection's model and checkpoint/version in deployment configuration. Use no model-management table for the MVP.
- **Reason** — Repeat attempts can finish partial work while preserving the frame and vector identity. Versioned configuration ties existing data to the settings that produced it.
- **Consequences** — Mark a video indexed only after all writes finish. Recovery from an interrupted attempt and configuration cutover remain open in the [schema](docs/database-schema.md#open-questions).

## ADR-011 — Dedicated PostgreSQL instance for local development

- **Status** — ACCEPTED
- **Decision** — Run local development in a separate Compose project with its own PostgreSQL service, volume, loopback port, and credentials. Reserve the development bootstrap role for setup and schema changes. Give the runtime role only the database, schema, and table privileges used by upload and local inspection.
- **Reason** — The existing instance grants database access to PUBLIC. A separate instance gives development an independent access boundary and keeps its setup separate from the existing databases and volume.
- **Consequences** — The development Make targets manage the separate instance. The existing instance continues to host the integration database with its existing configuration.

## ADR-012 — Post-upload video metadata

- **Status** — ACCEPTED
- **Decision** — After confirming the UUID row and stored original, run a metadata-only FFprobe pass in the upload worker. Persist validated duration, resolution, and FPS atomically with `metadata_ready`. Use `metadata_failed` only when recording a probe failure. Inspect the persisted status by UUID after an uncertain metadata commit.
- **Consequences** — The upload response still confirms storage with `201` and the UUID. Metadata processing adds request latency. A post-upload failure preserves the original, and the application leaves an unresolved metadata write for manual reconciliation. The development runtime role gets column-level UPDATE on just `duration`, `resolution`, `fps`, and `status`. The schema remains at migration 0001.
